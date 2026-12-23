// One request per process. Model memory returns to the OS between Assist stages.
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

void Recognize(Runtime& runtime, const std::string& data, std::ostream& out, std::atomic<bool>& done) {
  if (data.empty() || data.size() % 2 || data.size() > 32000 * 30)
    throw std::runtime_error("expected up to 30 seconds of PCM16");
  const int count = static_cast<int>((data.size() + 1599) / 1600);
  runtime.Subscribe<std::string>({}, "text", [&, count](const auto& text, const std::any& id) {
    if (std::any_cast<int>(id) == count) {
      out << text;
      done.store(true);
    }
  });
  for (int tick = 1; tick <= count; ++tick) {
    size_t start = (tick - 1) * 1600;
    std::vector<float> audio(800, 0.0F);
    for (size_t offset = 0; offset < 1600 && start + offset < data.size(); offset += 2) {
      const auto* p = reinterpret_cast<const unsigned char*>(data.data() + start + offset);
      audio[offset / 2] = static_cast<int16_t>(p[0] | (p[1] << 8)) / 32768.0F;
    }
    runtime.Push({}, "audio", std::move(audio), tick);
    runtime.Push({}, "need_reset", tick == 1, tick);
    runtime.Push({}, "is_eou", tick == count, tick);
  }
  while (!done.load()) std::this_thread::sleep_for(5ms);
}

void Synthesize(Runtime& runtime, const std::string& text, const std::string& voice,
                std::ostream& out, std::atomic<bool>& done) {
  runtime.Subscribe<SynthesizedAudio>({}, "audio", [&](const auto& audio, const std::any&) {
    for (const float sample : audio.samples) {
      const auto pcm = static_cast<int16_t>(std::clamp(sample, -1.0F, 1.0F) * 32767);
      out.write(reinterpret_cast<const char*>(&pcm), sizeof(pcm));
    }
    if (audio.is_last) done.store(true);
  });
  for (int tick = 1; !done.load(); ++tick) {
    runtime.Push<std::string>({}, "text", tick == 1 ? text : "", tick);
    runtime.Push({}, "voice", voice, tick);
    std::this_thread::sleep_for(20ms);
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
  if (argc != 5) return 2;
  try {
    const std::string stage = argv[1], voice = argv[3];
    std::string data{std::istreambuf_iterator<char>(std::cin), {}};
    std::ofstream out(argv[4], std::ios::binary);
    out.exceptions(std::ios::badbit | std::ios::failbit);
    std::atomic<bool> done{false};
    EnsureNodesRegistered();
    auto layout = ReadModelLayout(argv[2]);
    RuntimeManager manager(layout.core, layout.parts);
    auto runtime = manager.Model();
    if (stage == "asr") Recognize(*runtime, data, out, done);
    else if (stage == "tts") Synthesize(*runtime, data, voice, out, done);
    else if (stage == "function_calling") Converse(manager, data, voice == "voice_1" ? "female" : "male", out, done);
    else return 2;
    out.flush();
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "worker: " << error.what() << '\n';
    return 1;
  }
}
