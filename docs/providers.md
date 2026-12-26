# Model providers and gateways

Credentials are the agent's, not this tool's. When the harness runs inside an agent that
already terminates the provider connection (`rtk-proxy`, Claude Code, Codex, a gateway), that
agent holds the credential and this tool never sees it: there is no key flag, no key prompt, and
no key field in `config.yaml`. Each profile names an environment variable with `api_key_env` only
when the deployment has one, and a profile without it sends no credential at all, which is what a
local server or an authenticated gateway wants. Nothing here writes a secret to disk.

```bash
eng-harness providers
eng-harness run --provider openrouter --model vendor/model-id "Verify the RC step response"
eng-harness run --config examples/provider-profiles.yaml --provider cohere "Review this netlist"
eng-harness run --export-prompt --domain eecs --skill rtl_verification "Plan FIFO checks"
```

Built-ins include native Anthropic Messages, OpenAI Responses, Gemini generateContent and `local`
(Ollama-compatible default). Chat presets include OpenAI Chat, Gemini Chat, OpenRouter, DeepSeek,
Groq, Hugging Face Inference Providers, Mistral, NVIDIA NIM, Together, Fireworks, Z.ai, Cerebras,
DeepInfra, MiniMax, Moonshot, Qwen, Vercel AI Gateway and xAI. Presets
require a model slug from the chosen account or API unless a model is configured. All profiles
receive the same compiled system prompt and user question. The offline export returns `system` and
`user` for any chat or SDK that accepts text. No provider account is required for export or Phase 1.

| API family | Adapter and coverage |
|---|---|
| OpenAI Chat Completions | `api: chat_completions` appends `/chat/completions` to `base_url`. Can use a complete `endpoint` instead. Accepts bounded SSE and inert function-call proposals. |
| OpenAI Responses | `api: openai` uses `/responses`. Supports terminal Responses SSE events and inert function-call proposals. |
| Anthropic Messages | `api: anthropic` uses `/messages`. Its existing single-response adapter remains available. |
| Gemini generateContent | `api: gemini` uses `/models/{model}:generateContent`. Use a full regional Vertex URL template for Vertex and a caller-provided bearer token. |
| Native REST | `api: json` maps an explicit JSON POST and result. Use it for native APIs such as Cohere v2 Chat, supported synchronous Replicate predictions and Ollama native API. |
| Cloud SDK/IAM | Direct when a service accepts a bearer token/API key and a supported HTTP format. An authenticated gateway or caller-provided `httpx.Client` is the integration boundary for SDK-only signing, credential refresh or asynchronous lifecycle. |
| Local HTTP | `local` or a named Chat Completions profile for the server's interface. Use JSON mapping where a native endpoint returns a synchronous result. |

## Configuration

Under `providers`, give each named profile a `model` (or pass `--model`) and a `base_url` or
`endpoint`. Custom profiles default to `chat_completions`. A complete `endpoint` overrides path
construction and supports one URL-escaped `{model}` placeholder. `api_key_env` names an environment
variable. `api_key_header` overrides the default format header. The `Authorization` header uses
`Bearer`, while other key headers use the raw environment value. A custom profile without an
environment variable sends no credential. The legacy profiles keep their own default environment
variables. `extra_headers` and `extra_body` supply ordinary non-secret overrides.
`max_output_tokens`, `timeout_seconds` and `max_attempts` set the request limit, HTTP timeout and
retry count. Connection failures and accepted transient HTTP statuses are eligible for retry. An
interrupted response body is never replayed automatically. Chat profiles accept `token_parameter`
(`max_tokens` or `max_completion_tokens`) and `system_role` (`system`, `developer`, or merged
`user`). Enable `stream: true` for Chat Completions and Responses. The CLI still writes the
assembled answer once to stdout. Choose model-specific token and reasoning options through the
profile. [OpenAI streaming guide](https://developers.openai.com/api/docs/guides/streaming-responses)

With `json_api.request`, whole string values `{system}`, `{user}`, `{prompt}`, `{model}`,
`{max_output_tokens}` and `{effort}` are replaced recursively, preserving number types.
`{prompt}` combines the system prompt and question. `json_api.response.text` is a JSON Pointer to
a string or a list of strings. Optional JSON pointers supply model, input/output/cache token counts,
and finish reason with a `finish_map`. When a service returns an asynchronous job, the caller or
gateway owns polling, cancellation and conversion to a text response. Synchronous Replicate replies
work only when the prediction completes and exposes text in the returned output.
[Cohere v2 Chat](https://docs.cohere.com/v2/reference/chat)
[Replicate predictions](https://replicate.com/docs/topics/predictions/create-a-prediction)

The Python adapter seam exposes function tools for Chat Completions and Responses only. A returned
`ToolProposal` leaves the model's arguments as untrusted JSON text. No tool is run by the provider
adapter, and the prompt-only CLI never offers tools to a model. The execution plane requires a
validated plan, opt-in policy and independent approval as applicable.

## Provider inventory

Routes below address the supplied inventory. Except for local wire fixtures, no live account,
regional host or vendor SDK was exercised. Check deployment-specific addresses, model IDs, available
capabilities and credentials before enabling a profile.

| Provider or server | Integration route |
|---|---|
| OpenAI, Anthropic, Google AI Studio | Native profiles plus OpenAI Chat and Gemini Chat presets. |
| Mistral, xAI/Grok, DeepSeek, Moonshot/Kimi, Z.ai/GLM, MiniMax | Chat profile. Each has a preset. Configure regional deployments explicitly. |
| Alibaba Qwen/DashScope, Baidu ERNIE/Qianfan, Baichuan, StepFun, 01.AI/Yi, Liquid AI, Upstage/Solar | Qwen preset or custom Chat profile for the region or account's compatible base URL. |
| Tencent Hunyuan | Signed Tencent Cloud API through an authenticated SDK bridge or a configured compatible gateway. |
| Cohere, Writer/Palmyra, Naver HyperCLOVA X | Native synchronous JSON profile with field mappings for the selected model/deployment. |
| AI21 | Chat profile when the selected API speaks Chat Completions. JSON profile for other synchronous text shapes. |
| Aleph Alpha | Deployment-specific Responses-compatible endpoint or synchronous JSON profile. |
| Perplexity Sonar and Agent API | Use Sonar Chat or Responses-compatible endpoint per published API. |
| NVIDIA NIM | Hosted preset or self-hosted Chat profile. |
| Meta Llama, Amazon Nova, Microsoft Phi | Select the model on a compatible host or gateway. |
| Bedrock | Regional OpenAI-compatible endpoint and Bedrock bearer key for supported models. For Converse or Invoke, use a scoped SDK gateway. |
| Azure AI Foundry and Azure OpenAI | Use Chat or Responses with the v1 endpoint or exact deployment URL/API-version query. Configure `api-key` or a short-lived Entra bearer token. |
| Google Vertex AI | Regional generateContent endpoint plus bearer token. Caller owns IAM refresh. |
| OCI, IBM watsonx, Databricks, Snowflake Cortex, SAP AI Core | Deployment-specific Chat, Responses or JSON profile when the selected REST interface and credential allow it. Use a gateway for IAM signing or interface translation. |
| Groq, Cerebras, SambaNova, Together, Fireworks, DeepInfra, Nebius, Hyperbolic, Novita, Featherless, Inference.net | OpenAI-compatible profiles. Groq, Cerebras, Together, Fireworks and DeepInfra have presets. |
| Baseten, Hugging Face Inference Providers, Cloudflare Workers AI, DigitalOcean Gradient, OVHcloud, Scaleway, Lambda | Preset for Hugging Face. Use the exact compatible gateway, account or deployment URL for others. |
| Replicate and RunPod | Model-specific synchronous JSON profiles or a gateway that owns the job lifecycle. |
| OpenRouter, Vercel AI Gateway, LiteLLM, Portkey, Requesty, AI/ML API | OpenRouter or Vercel presets and configurable Chat/Responses gateway profiles. |
| Eden AI, Unify, Martian, Cloudflare AI Gateway, Kong AI, Helicone, TrueFoundry | Configure the compatible route from the deployed gateway or use a JSON mapping for synchronous native text. |
| Ollama, vLLM, SGLang, llama.cpp, Hugging Face TGI, LM Studio, LocalAI, MLX LM, MLC LLM, KoboldCpp, Text Generation WebUI | Configure a local Chat base URL when enabled. For native Ollama/SGLang-style POST APIs use a JSON profile. |
| Triton, KServe, MLServer, BentoML and Ray Serve | Use a deployment exposing Chat Completions or a synchronous JSON text contract. gRPC-only, tensor-only, embeddings-only and control endpoints need a bridge or SDK. |

Primary starting points for deployment-specific setup are
[OpenRouter compatibility](https://www.openrouter.ai/docs/guides/features/compatibility),
[Hugging Face Inference Providers](https://huggingface.co/docs/inference-providers/index),
[LiteLLM's provider registry](https://docs.litellm.ai/docs/providers),
[Bedrock API families](https://docs.aws.amazon.com/bedrock/latest/userguide/apis.html),
[Azure v1 model APIs](https://learn.microsoft.com/azure/foundry/openai/how-to/model-router-apis)
and [Perplexity compatibility](https://docs.perplexity.ai/docs/agent-api/openai-compatibility).

Additional preset references include [xAI](https://api.x.ai/docs/), [Kimi](https://platform.kimi.ai/docs/api/chat),
[MiniMax](https://platform.minimax.io/docs/api-reference/text-openai-api),
[Qwen](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope),
[Cerebras](https://inference-docs.cerebras.ai/api-reference/authentication),
[DeepInfra](https://docs.deepinfra.com/chat/overview), and
[Vercel AI Gateway](https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions).
