// Resident speech workers use length-prefixed messages on private pipes.
#include "giga_edge/lib/model_layout/model_layout.h"
#include "giga_edge/lib/runtime_manager/runtime_manager.h"
#include "giga_edge/modules/assistant_core/contracts/types.h"
#include "giga_edge/modules/mcp/capability.h"
#include "giga_edge/modules/mcp_http/http_connection.h"
#include "giga_edge/modules/tts/synthesized_audio.h"
#include "giga_edge/modules/web_transport_curl/curl_web_transport.h"
#include "giga_edge/nodes/registration.h"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <condition_variable>
#include <mutex>
#include <cstdint>
#include <limits>
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <thread>

using namespace giga_edge;
using namespace std::chrono_literals;

namespace {
std::string Setting(const char* key) {
  const char* value = std::getenv(key);
  if (!value || !*value) throw std::runtime_error(std::string("missing ") + key);
  return value;
}

class Recognizer {
 public:
  explicit Recognizer(Runtime& runtime) : runtime_(runtime) {
    runtime_.Subscribe<std::string>({}, "text", [this](const auto& text, const std::any& id) {
      if (std::any_cast<int>(id) == last_tick_.load()) {
        result_ = text;
        done_.store(true);
      }
    });
  }

  std::string Run(const std::string& data) {
    if (data.empty() || data.size() % 2 || data.size() > 32000 * 30)
      throw std::runtime_error("expected up to 30 seconds of PCM16");
    const int count = static_cast<int>((data.size() + 1599) / 1600);
    if (tick_ > std::numeric_limits<int>::max() - count) tick_ = 0;
    done_.store(false);
    last_tick_.store(tick_ + count);
    for (int i = 0; i < count; ++i) {
      ++tick_;
      size_t start = i * 1600;
      std::vector<float> audio(800, 0.0F);
      for (size_t offset = 0; offset < 1600 && start + offset < data.size(); offset += 2) {
        const auto* p = reinterpret_cast<const unsigned char*>(data.data() + start + offset);
        audio[offset / 2] = static_cast<int16_t>(p[0] | (p[1] << 8)) / 32768.0F;
      }
      runtime_.Push({}, "audio", std::move(audio), tick_);
      runtime_.Push({}, "need_reset", i == 0, tick_);
      runtime_.Push({}, "is_eou", i + 1 == count, tick_);
    }
    while (!done_.load()) std::this_thread::sleep_for(2ms);
    return result_;
  }

 private:
  Runtime& runtime_;
  int tick_ = 0;
  std::atomic<int> last_tick_{0};
  std::atomic<bool> done_{false};
  std::string result_;
};

// The private pipe uses uint32 little-endian lengths on supported hosts.
bool ReadFrame(std::string& data, uint32_t limit) {
  uint32_t size = 0;
  if (!std::cin.read(reinterpret_cast<char*>(&size), sizeof(size))) {
    if (std::cin.eof() && std::cin.gcount() == 0) return false;
    throw std::runtime_error("incomplete frame");
  }
  if (!size || size > limit) throw std::runtime_error("invalid frame size");
  data.resize(size);
  if (!std::cin.read(data.data(), size)) throw std::runtime_error("incomplete frame payload");
  return true;
}

void WriteFrame(const std::string& data) {
  const auto size = static_cast<uint32_t>(data.size());
  std::cout.write(reinterpret_cast<const char*>(&size), sizeof(size));
  std::cout.write(data.data(), size).flush();
  if (!std::cout) throw std::runtime_error("output pipe closed");
}

void ServeAsr(Runtime& runtime) {
  Recognizer recognizer(runtime);
  std::string audio;
  while (ReadFrame(audio, 960000)) WriteFrame(recognizer.Run(audio));
}

class Synthesizer {
 public:
  explicit Synthesizer(Runtime& runtime) : runtime_(runtime) {
    subscription_ = runtime_.Subscribe<SynthesizedAudio>({}, "audio", [this](const auto& audio, const std::any&) {
      std::lock_guard<std::mutex> lock(mutex_);
      if (audio.samples.size() > (16000000 - pcm_.size()) / sizeof(int16_t)) {
        oversized_ = true;
      } else {
        for (const float sample : audio.samples) {
          const auto value = static_cast<int16_t>(std::clamp(sample, -1.0F, 1.0F) * 32767);
          pcm_.append(reinterpret_cast<const char*>(&value), sizeof(value));
        }
      }
      last_ = audio.is_last;
      ready_ = true;
      received_.notify_one();
    });
  }

  ~Synthesizer() { runtime_.Unsubscribe(subscription_); }

  std::string Run(const std::string& text, const std::string& voice) {
    if (text.empty()) throw std::runtime_error("empty synthesis request");
    pcm_.clear();
    bool first = true;
    for (;;) {
      if (tick_ == std::numeric_limits<int>::max()) tick_ = 0;
      ++tick_;
      runtime_.Push<std::string>({}, "text", first ? text : "", tick_);
      runtime_.Push({}, "voice", voice, tick_);
      first = false;
      std::unique_lock<std::mutex> lock(mutex_);
      received_.wait(lock, [this] { return ready_; });
      ready_ = false;
      if (oversized_) throw std::runtime_error("synthesis output too large");
      if (last_) return std::move(pcm_);
      lock.unlock();
      std::this_thread::sleep_for(20ms);
    }
  }

 private:
  Runtime& runtime_;
  NodeSubscriptionId subscription_;
  int tick_ = 0;
  std::mutex mutex_;
  std::condition_variable received_;
  bool ready_ = false;
  bool last_ = false;
  bool oversized_ = false;
  std::string pcm_;
};

void ServeTts(Runtime& runtime) {
  Synthesizer synth(runtime);
  std::string payload;
  while (ReadFrame(payload, 16385)) {
    if (payload[0] != 1 && payload[0] != 2) throw std::runtime_error("unknown voice");
    WriteFrame(synth.Run(payload.substr(1), payload[0] == 1 ? "voice_1" : "voice_2"));
  }
}

void Converse(RuntimeManager& manager, const std::string& query, const std::string& gender,
              std::ostream& out, std::atomic<bool>& done) {
  auto transport = web_transport_curl::CreateCurlWebTransport(Setting("GIGA_EDGE_HA_URL"));
  if (!transport) throw std::runtime_error("no curl transport");
  mcp_http::HttpConnectionOptions options;
  options.headers.emplace_back("Authorization", "Bearer " + Setting("GIGA_EDGE_HA_TOKEN"));
  auto connection = mcp_http::CreateHttpConnection(transport, std::move(options));
  if (!connection) throw std::runtime_error("no MCP connection");
  auto mcp = giga_edge::mcp::CreateMcpCapability(manager);
  manager.RegisterCapability<giga_edge::mcp::IMCPCapability>(mcp);
  mcp->OnConnectionAdded("ha", connection);
  auto deadline = std::chrono::steady_clock::now() + 12s;
  while (mcp->GetServerIds().empty() && std::chrono::steady_clock::now() < deadline)
    std::this_thread::sleep_for(20ms);
  auto runtime = manager.Model();
  if (!mcp->GetServerIds().empty()) {
    runtime->Subscribe<AssistantResult>({}, "assistant_result", [&](const auto& result, const std::any&) {
      if (result.is_final && result.tool_calls.empty() && result.status != AssistantStatus::SKIPPED) {
        if (result.status == AssistantStatus::OK) out << result.text;
        else std::cerr << "SDK command failed: " << result.error << '\n';
        done.store(true);
      }
    });
    for (int tick = 1; !done.load(); ++tick) {
      runtime->Push<std::string>({}, "text", tick == 1 ? query : "", tick);
      for (const auto* key : {"follow_up", "cancel", "dialogue_reset", "speech_synthesized"})
        runtime->Push({}, key, false, tick);
      runtime->Push({}, "gender", gender, tick);
      runtime->Push<std::string>({}, "pronoun", "formal", tick);
      std::this_thread::sleep_for(30ms);
    }
  }
  connection->close();
  mcp->OnConnectionRemoved("ha");
  transport->Shutdown();
  if (!done.load()) throw std::runtime_error("MCP unavailable");
}
} // namespace

int main(int argc, char** argv) {
  const bool resident = argc == 3 && (std::string(argv[1]) == "asr-server" || std::string(argv[1]) == "tts-server");
  if (!resident && argc != 5) return 2;
  try {
    const std::string stage = argv[1];
    std::atomic<bool> done{false};
    EnsureNodesRegistered();
    auto layout = ReadModelLayout(argv[2]);
    RuntimeManager manager(layout.core, layout.parts);
    auto runtime = manager.Model();
    if (resident) {
      if (stage == "asr-server") ServeAsr(*runtime);
      else ServeTts(*runtime);
      return 0;
    }
    const std::string voice = argv[3];
    std::string data{std::istreambuf_iterator<char>(std::cin), {}};
    std::ofstream out(argv[4], std::ios::binary);
    out.exceptions(std::ios::badbit | std::ios::failbit);
    if (stage == "asr") out << Recognizer(*runtime).Run(data);
    else if (stage == "tts") out << Synthesizer(*runtime).Run(data, voice);
    else if (stage == "function_calling") Converse(manager, data, voice == "voice_1" ? "female" : "male", out, done);
    else return 2;
    out.flush();
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "worker: " << error.what() << '\n';
    return 1;
  }
}
