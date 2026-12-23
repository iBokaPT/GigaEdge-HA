# Assist supplies activation and segmentation. Only speech and command graphs run here.
set(MODULES assistant_core common features function_calling llm mcp mcp_http model
    personalization smart_home_ha tts web web_transport_curl)
set(ONNXRUNTIME_ENABLED ON)
set(USE_VITS_BACKEND ON)
set(LLAMA_CPP_ENABLED ON)
set(TFLITE_ENABLED OFF)
