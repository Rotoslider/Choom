// Core type definitions for Choom AI Companion

// ============================================================================
// Entity Types (matching Prisma schema)
// ============================================================================

export interface ChoomPermissions {
  ssh: boolean;
}

export interface Choom {
  id: string;
  companionId: string | null; // Custom memory ID - if null, uses id for memory isolation
  name: string;
  description: string | null;
  avatarUrl: string | null;
  systemPrompt: string;
  imageSettings: ImageSettings | null;
  permissions?: ChoomPermissions;
  voiceId: string | null;
  ttsProviderId: string | null;  // TTS server (references settings.ttsProviders[]); null = global
  llmModel: string | null;
  llmEndpoint: string | null;
  llmProviderId: string | null;
  llmTimeoutSec: number | null;
  llmFallbackModel1: string | null;
  llmFallbackProvider1: string | null;
  llmFallbackModel2: string | null;
  llmFallbackProvider2: string | null;
  groupChatModel: string | null;
  groupChatProvider: string | null;
  wakeModel: string | null;
  wakeProvider: string | null;
  createdAt: Date;
  updatedAt: Date;
}

export interface Chat {
  id: string;
  title: string | null;
  choomId: string;
  archived: boolean;
  activeProjectFolder?: string | null;
  createdAt: Date;
  updatedAt: Date;
  messages?: Message[];
}

export interface Message {
  id: string;
  chatId: string;
  role: MessageRole;
  content: string;
  toolCalls: ToolCall[] | null;
  toolResults: ToolResult[] | null;
  createdAt: Date;
}

export interface GeneratedImage {
  id: string;
  choomId: string;
  prompt: string;
  imageUrl: string;
  settings: ImageGenerationSettings | null;
  createdAt: Date;
}

// ============================================================================
// Message Types
// ============================================================================

export type MessageRole = 'user' | 'assistant' | 'system' | 'tool';

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface ToolResult {
  toolCallId: string;
  name: string;
  result: unknown;
  error?: string;
}

// ============================================================================
// Settings Types
// ============================================================================

export interface VisionSettings {
  endpoint: string;    // default: same as LLM endpoint
  model: string;       // vision model name
  maxTokens: number;   // default: 1024
  temperature: number; // default: 0.3
  visionProviderId?: string; // Provider for vision (references settings.providers[])
  apiKey?: string;     // API key (resolved from provider or manual)
}

export interface LLMProviderConfig {
  id: string;              // 'local' | 'anthropic' | 'openai' | custom UUID
  name: string;            // Display name
  type: 'openai' | 'anthropic'; // API format
  endpoint: string;        // API base URL
  apiKey?: string;         // API key
  models: string[];        // Available model names
}

export interface LLMModelProfile {
  modelId: string;           // e.g. "qwen/qwen3.5-397b-a17b"
  label?: string;            // e.g. "Qwen 3.5 397B"
  builtIn?: boolean;         // shipped defaults (can override, can't delete)
  // Standard params
  temperature?: number;
  topP?: number;
  maxTokens?: number;
  contextLength?: number;
  frequencyPenalty?: number;
  presencePenalty?: number;
  // Extended params (NVIDIA/provider-specific)
  topK?: number;
  repetitionPenalty?: number;
  enableThinking?: boolean;
  // For a model whose thinking is set with the OpenAI-style reasoning_effort
  // field instead of chat_template_kwargs.enable_thinking (Qwen4 in LM Studio
  // ignores the latter and keeps thinking, 2026-12-04). This is the effort used
  // when thinking is on; enableThinking === false sends 'none'. Leave unset for
  // every other model: the field is then not sent at all.
  reasoningEffort?: 'minimal' | 'low' | 'medium' | 'high' | 'xhigh';
  // The model's conversational REPLY arrives on delta.reasoning_content when
  // thinking is off (Qwen 3.6 GGUF in LM Studio). The agentic loop then uses
  // that channel as the reply when there is no normal content and no tool
  // call. Leave unset for models whose reasoning channel is genuine
  // chain-of-thought (Gemma 4) — there the loop nudges instead of salvaging.
  replyInReasoning?: boolean;
  // Which tool definitions a turn sends. 'full' = every tool (default; cloud
  // models). 'skills' = a core set plus the skills matched to the message,
  // tools used earlier in the chat, and anything opened with open_skill —
  // ~5k tokens of schema per iteration instead of ~14k, and a short list for
  // a small model to choose from. See lib/tool-exposure.ts.
  toolExposure?: 'full' | 'skills';
  // Help for the model (2026-12-18, lib/harness-switches.ts). Each one unset
  // = on for a local model, off for a cloud model.
  forceToolOnIntent?: boolean;
  shortToolDescriptions?: boolean;
  compressToolOutputs?: boolean;
  planFirst?: boolean;
  pushOnGiveUp?: boolean;
}

export interface VisionModelProfile {
  modelId: string;
  label?: string;
  builtIn?: boolean;
  maxTokens?: number;
  temperature?: number;
  /** Use maxImageDimension instead of the model's own image size (read from its files). */
  customImageSize?: boolean;
  maxImageDimension?: number;      // only with customImageSize
  maxImageSizeBytes?: number;      // replaces hardcoded 10MB
  supportedFormats?: string[];     // e.g. ['png', 'jpeg', 'webp']
  outputFormat?: string;           // convert to before sending
  // Sent as reasoning_effort with every look, for a model that sets thinking
  // that way (Qwen4 in LM Studio: none / low / high / xhigh). Unset = not sent,
  // and the model uses its own default.
  reasoningEffort?: 'none' | 'minimal' | 'low' | 'medium' | 'high' | 'xhigh';
}

export interface TTSProviderConfig {
  id: string;
  name: string;
  endpoint: string;
  notes?: string;
}

export interface AppSettings {
  llm: LLMSettings;
  tts: TTSSettings;
  stt: STTSettings;
  imageGen: ImageGenSettings;
  weather: WeatherSettings;
  search: SearchSettings;
  memory: MemorySettings;
  appearance: AppearanceSettings;
  vision: VisionSettings;
  homeAssistant: HomeAssistantSettings;
  providers?: LLMProviderConfig[];
  // TTS servers a Choom can be pinned to (Choom.ttsProviderId).
  ttsProviders?: TTSProviderConfig[];
  modelProfiles?: LLMModelProfile[];
  visionProfiles?: VisionModelProfile[];
  // Human owner identity — the user's name and location, used everywhere a Choom
  // would otherwise say the generic word "user" (1:1 prompt, group rooms, Signal).
  ownerName?: string;
  ownerLocation?: string;
}

/** The chat a cached prompt belongs to (LLMSettings.cacheKeepAlive). */
export interface CacheKeepAliveOwner {
  choomId: string;
  choomName: string;
  chatId: string;
  /** historyWindowStart when the turn ran; once the chat's window moves on, the cached history is no longer hers. */
  windowStart: number;
  /** The provider that answers (filled in once the route has chosen it), for the usage record. */
  providerId?: string;
}

export interface LLMSettings {
  endpoint: string;
  model: string;
  temperature: number;
  maxTokens: number;
  contextLength: number;
  topP: number;
  frequencyPenalty: number;
  presencePenalty: number;
  llmProviderId?: string;  // Global default provider (references settings.providers[])
  // Extended params (provider-specific)
  topK?: number;
  repetitionPenalty?: number;
  enableThinking?: boolean;
  reasoningEffort?: 'minimal' | 'low' | 'medium' | 'high' | 'xhigh'; // see LLMModelProfile.reasoningEffort
  replyInReasoning?: boolean; // see LLMModelProfile.replyInReasoning
  toolExposure?: 'full' | 'skills'; // see LLMModelProfile.toolExposure
  /** Anthropic prompt-cache lifetime for this turn: '1h' in her own chats, 5 minutes in rooms and delegations (lib/anthropic-client.ts). */
  promptCacheTtl?: '5m' | '1h';
  /**
   * Whose cached prompt the keep-alive may read again between her messages
   * (lib/cache-keepalive.ts); set by the chat route for her own chats. Plain data: the
   * settings are copied from layer to layer, and every copy points at this same object.
   */
  cacheKeepAlive?: CacheKeepAliveOwner;
  // Planner model — optional fast model for plan creation (JSON generation)
  plannerModel?: string;
  plannerEndpoint?: string;
  plannerProviderId?: string;
  // Simple tasks model — optional lightweight model for routine tool calls
  // (reminders, habits, calendar, weather, tasks, memory)
  simpleTasksModel?: string;
  simpleTasksProviderId?: string;
  simpleTasksEnabled?: boolean;
  // Tool-output context compression (freshness-tiered): keeps the freshest tool
  // result full but trims stale re-sends of large tool payloads in the agentic
  // loop. Deterministic, relevance/error-preserving. Off by default.
  compressToolOutputs?: boolean;
  // Help for the model, resolved per turn from the model's profile by the chat
  // route (lib/harness-switches.ts). Not set from the settings panel; during a
  // turn compressToolOutputs above also holds the resolved value.
  forceToolOnIntent?: boolean;
  shortToolDescriptions?: boolean;
  planFirst?: boolean;
  pushOnGiveUp?: boolean;
  // Wake-ups (heartbeats / self follow-ups with a fresh context) get their
  // grounding (weather, calendar, house, inbox, memories) pre-run by the
  // server as a completed tool exchange. OFF unless true: measured slower
  // and costlier than letting her ground herself (see lib/chat-stream.ts).
  heartbeatGrounding?: boolean;
  // Group-room creator model — when set, the room CREATOR (the first/host seat,
  // which is the fragile first-responder) uses this model in group turns,
  // regardless of her own default. Invited Chooms keep their own model. Lets you
  // pin a reliable model on the host seat while mixing models for diversity.
  roomCreatorModel?: string;
  roomCreatorProviderId?: string;
}

export interface TTSSettings {
  endpoint: string;
  defaultVoice: string;
  autoPlay: boolean;
  speed: number;
}

export interface STTSettings {
  endpoint: string;
  language: string;
  inputMode: STTInputMode;
  vadSensitivity: number;
}

export type STTInputMode = 'push-to-talk' | 'toggle' | 'vad';

// Which image engine makes the Chooms' pictures (Settings > Image): Forge with each Choom's own Klein
// settings, or MiniMax H3 Image on the NUC (lib/h3-image-client.ts), which has one fixed recipe.
export type ImageEngine = 'forge' | 'h3image';

export interface ImageGenSettings {
  endpoint: string;
  engine?: ImageEngine;   // default 'forge'
  h3Endpoint?: string;    // default: Forge's host on port 7870
  // General defaults
  defaultCheckpoint: string;
  defaultSampler: string;
  defaultScheduler: string;
  defaultSteps: number;
  defaultCfgScale: number;
  defaultDistilledCfg: number; // For Flux models
  defaultWidth: number;
  defaultHeight: number;
  defaultNegativePrompt: string;
  // Self-portrait specific settings
  selfPortrait: SelfPortraitSettings;
}

export interface SelfPortraitSettings {
  enabled: boolean;
  checkpoint: string;
  sampler: string;
  scheduler: string;
  steps: number;
  cfgScale: number;
  distilledCfg: number;
  width: number;
  height: number;
  negativePrompt: string;
  loras: LoraConfig[];
  promptPrefix: string; // Added before the generated prompt
  promptSuffix: string; // Added after the generated prompt
}

// Complete settings for one image generation mode
export interface ImageModeSettings {
  checkpoint?: string;
  checkpointType?: CheckpointType;
  // VAE / text-encoder files loaded alongside the checkpoint (Forge
  // `forge_additional_modules`). Empty/undefined falls back to the defaults for
  // the checkpoint type. Names come from Forge's /sdapi/v1/sd-modules.
  modules?: string[];
  // Reference images fed to edit-capable models (Flux.2 Klein, Flux.1 Kontext,
  // Qwen-Image-Edit, ...) via Forge's "ImageStitch Integrated" script.
  referenceImages?: ReferenceImage[];
  // Longest side each reference is downscaled to before VAE encoding.
  referenceMaxDim?: number;
  loras?: LoraConfig[];
  negativePrompt?: string;
  promptPrefix?: string; // Added before the prompt
  promptSuffix?: string; // Added after the prompt
  sampler?: string;
  scheduler?: string;
  steps?: number;
  cfgScale?: number;
  distilledCfg?: number;
  width?: number;
  height?: number;
  seed?: number; // -1 for random
  size?: ImageSize;
  aspect?: ImageAspect;
  upscale?: boolean;
  // Forge hires-fix: a second denoising pass at hiresScale x the base size,
  // references still attached. NOT for Klein: pixel-space upscalers come out
  // crunchy at any denoise, and latent upscale (what this sends) smears dark
  // grime on skin and clothes — see image-gen-client.ts and the README. For
  // Klein the fix for small faces is the xx-large size. Kept for other
  // checkpoints; latent needs denoise 0.45-0.50 (ghosts below, drifts above).
  // When both this and `upscale` are on, hires-fix wins.
  hiresFix?: boolean;
  hiresScale?: number; // default 2
  hiresDenoise?: number; // default 0.5
  hiresSteps?: number; // second-pass steps, default 6
  // Image autonomy: which of size / aspect the Choom may choose per image.
  // The tool's size/aspect arguments are ignored for whatever is off, so the
  // setting is enforced, not just suggested in the system prompt. Split
  // because they are different risks: with Klein a Choom picking "small" for
  // a group shot loses the faces, but picking landscape for a selfie of
  // herself on a dock is exactly the kind of choice worth giving her.
  choomDecidesSize?: boolean;
  choomDecidesAspect?: boolean;
  // Legacy single toggle (both at once). Read as a fallback for either new
  // field when that field is unset; the edit panel migrates it on save.
  choomDecides?: boolean;
}

export function imageAutonomy(mode: Pick<ImageModeSettings, 'choomDecides' | 'choomDecidesSize' | 'choomDecidesAspect'> | undefined): { size: boolean; aspect: boolean } {
  if (!mode) return { size: false, aspect: false };
  return {
    size: !!(mode.choomDecidesSize ?? mode.choomDecides),
    aspect: !!(mode.choomDecidesAspect ?? mode.choomDecides),
  };
}

export interface ImageSettings {
  // This Choom's image engine, over Settings > Image's; absent means Settings'.
  engine?: ImageEngine;
  // General image generation settings (for regular image requests)
  general?: ImageModeSettings;
  // Self-portrait settings (for generating images of the Choom itself)
  selfPortrait?: ImageModeSettings & {
    characterPrompt?: string; // Base prompt describing what the character looks like
  };
}

export interface LoraConfig {
  name: string;
  weight: number;
  triggerWords?: string;
}

// Checkpoint architectures Choom knows how to configure. 'klein' covers the
// Flux.2 family (Klein 4B/9B), which needs a different VAE and text encoder
// than Flux.1 despite sharing "flux" in the filename.
export type CheckpointType = 'pony' | 'flux' | 'klein' | 'other';

// A user-supplied reference image attached to a Choom's image settings, e.g. a
// character sheet. Stored on disk under REFERENCE_IMAGES_ROOT/<choomId>/;
// `file` is the bare filename, never a path.
export interface ReferenceImage {
  id: string;
  file: string;
  label?: string;
  enabled?: boolean;
  width?: number;
  height?: number;
}

export interface ImageGenerationSettings {
  prompt: string;
  negativePrompt?: string;
  checkpoint?: string;
  sampler?: string;
  scheduler?: string;
  steps?: number;
  cfgScale?: number;
  distilledCfg?: number; // For Flux models
  width?: number;
  height?: number;
  seed?: number;
  loras?: LoraConfig[];
  // Base64-encoded reference images (no data: prefix), already resolved from disk.
  referenceImages?: string[];
  referenceMaxDim?: number;
  // Second-pass hires-fix; omitted means a single pass.
  hiresFix?: HiresFixSettings;
  // Mode indicators
  isSelfPortrait?: boolean;
  // H3 Image: who the reference pictures are, in order (their <Picture N> names), and what the
  // picture is for (shown in Glass Studio's job list while it borrows the GPU).
  referenceSubjects?: { name: string; count: number }[];
  label?: string;
  engine?: ImageEngine;
}

export interface HiresFixSettings {
  scale: number;
  denoise: number;
  steps: number;
}

export const HIRES_FIX_DEFAULTS: HiresFixSettings = { scale: 2, denoise: 0.5, steps: 6 };

// Aspect ratio presets
export type AspectRatio = '1:1' | '4:3' | '3:4' | '16:9' | '9:16' | '3:2' | '2:3' | 'custom';

export interface AspectRatioPreset {
  ratio: AspectRatio;
  label: string;
  width: number;
  height: number;
}

export const ASPECT_RATIO_PRESETS: AspectRatioPreset[] = [
  { ratio: '1:1', label: 'Square (1:1)', width: 1024, height: 1024 },
  { ratio: '4:3', label: 'Landscape (4:3)', width: 1152, height: 896 },
  { ratio: '3:4', label: 'Portrait (3:4)', width: 896, height: 1152 },
  { ratio: '16:9', label: 'Wide (16:9)', width: 1344, height: 768 },
  { ratio: '9:16', label: 'Tall (9:16)', width: 768, height: 1344 },
  { ratio: '3:2', label: 'Photo (3:2)', width: 1216, height: 832 },
  { ratio: '2:3', label: 'Photo Portrait (2:3)', width: 832, height: 1216 },
];

// ============================================================================
// New Image Size/Aspect System
// ============================================================================

export type ImageSize = 'small' | 'medium' | 'large' | 'x-large' | 'xx-large';
export type ImageAspect = 'portrait' | 'portrait-tall' | 'square' | 'landscape' | 'wide';

export const IMAGE_SIZES: Record<ImageSize, number> = {
  small: 768,
  medium: 1024,
  large: 1536,
  'x-large': 1856,
  // 2048 on the long side is 2.4MP landscape / 3.1MP portrait — the biggest
  // Klein 9B renders cleanly in one pass. Faces in a group shot need the
  // pixels, and a second pass cannot supply them: pixel-space hires-fix
  // over-sharpens Klein into crunch, latent hires-fix smears grime.
  'xx-large': 2048,
};

export const IMAGE_ASPECTS: Record<ImageAspect, { ratio: string; label: string; w: number; h: number }> = {
  portrait: { ratio: '3:4', label: 'Portrait (3:4)', w: 3, h: 4 },
  'portrait-tall': { ratio: '9:16', label: 'Portrait Tall (9:16)', w: 9, h: 16 },
  square: { ratio: '1:1', label: 'Square (1:1)', w: 1, h: 1 },
  landscape: { ratio: '16:9', label: 'Landscape (16:9)', w: 16, h: 9 },
  wide: { ratio: '21:9', label: 'Wide (21:9)', w: 21, h: 9 },
};

/** Round to nearest multiple of 32 */
function roundTo32(n: number): number {
  return Math.round(n / 32) * 32;
}

/**
 * Compute image dimensions from size + aspect.
 * Size = longest side, aspect determines the ratio.
 */
export function computeImageDimensions(
  size: ImageSize,
  aspect: ImageAspect
): { width: number; height: number } {
  // Weak models sometimes pass an aspect with quote/backslash bleed from XML
  // tool-call parsing (e.g. `wide\"`). Coerce into a valid key or fall back
  // to 'square' rather than destructuring undefined.
  const sizeKey = IMAGE_SIZES[size] ? size : 'medium';
  const longestSide = IMAGE_SIZES[sizeKey];
  const aspectKey = IMAGE_ASPECTS[aspect] ? aspect : 'square';
  if (aspectKey !== aspect) {
    console.warn(`   ⚠️  Unknown image aspect "${aspect}" — falling back to "square"`);
  }
  const { w, h } = IMAGE_ASPECTS[aspectKey];

  if (w >= h) {
    // Landscape or square - width is the longest side
    const width = roundTo32(longestSide);
    const height = roundTo32(longestSide * (h / w));
    return { width, height };
  } else {
    // Portrait - height is the longest side
    const height = roundTo32(longestSide);
    const width = roundTo32(longestSide * (w / h));
    return { width, height };
  }
}

export interface WeatherSettings {
  apiKey: string;
  provider: 'openweathermap' | 'weatherapi';
  location: string;
  latitude?: number;
  longitude?: number;
  useCoordinates?: boolean;
  units: 'metric' | 'imperial';
  cacheMinutes: number;
}

export interface SearchSettings {
  provider: 'brave' | 'searxng' | 'serpapi';
  braveApiKey?: string;
  searxngEndpoint?: string;
  serpApiKey?: string;
  maxResults: number;
}

export interface MemorySettings {
  endpoint: string;
  autoRecall: boolean;
  recallLimit: number;
}

export interface HomeAssistantSettings {
  baseUrl: string;
  accessToken: string;
  entityFilter?: string;
  injectIntoPrompt: boolean;
  promptEntities?: string;
  cacheSeconds: number;
  // Only entities Home Assistant itself exposes to Assist (Settings → Voice
  // assistants → Expose). The same curated list HA's own assistant sees — on
  // this homestead 60 entities instead of 1,016 (2026-09-12).
  assistExposedOnly?: boolean;
}

export interface AppearanceSettings {
  theme: 'light' | 'dark' | 'system';
  accentColor: string;
  fontSize: 'small' | 'medium' | 'large';
  animationsEnabled: boolean;
}

// ============================================================================
// Service Status Types
// ============================================================================

export type ServiceStatus = 'connected' | 'disconnected' | 'checking';

export interface ServiceHealth {
  llm: ServiceStatus;
  tts: ServiceStatus;
  stt: ServiceStatus;
  imageGen: ServiceStatus;
  memory: ServiceStatus;
  weather: ServiceStatus;
  search: ServiceStatus;
  searxng: ServiceStatus;
}

export interface HealthCheckResult {
  service: keyof ServiceHealth;
  status: ServiceStatus;
  latency?: number;
  error?: string;
  details?: Record<string, unknown>;
}

// ============================================================================
// API Request/Response Types
// ============================================================================

export interface ChatRequest {
  choomId: string;
  chatId: string;
  message: string;
  includeContext?: boolean;
}

export interface ChatResponse {
  id: string;
  content: string;
  toolCalls?: ToolCall[];
  finishReason: 'stop' | 'tool_calls' | 'length' | 'error';
}

export interface StreamingChatChunk {
  // 'thinking': the model's reasoning (reasoning_content / <think> blocks),
  // display-only — shown in its own box, never accumulated into the reply,
  // never persisted, never spoken by TTS.
  type: 'content' | 'thinking' | 'retract_partial' | 'status' | 'tool_call' | 'tool_result' | 'image_generated' | 'agent_iteration' | 'file_created' | 'compaction' | 'plan_created' | 'plan_step_update' | 'plan_completed' | 'done' | 'error';
  content?: string;
  length?: number; // retract_partial: chars to remove from end of accumulated content
  toolCall?: ToolCall;
  toolResult?: ToolResult;
  imageUrl?: string;
  imageId?: string;
  prompt?: string;
  error?: string;
  resolvedModel?: string;
  iteration?: number;
  maxIterations?: number;
  path?: string;
  messagesDropped?: number;
  tokensBefore?: number;
  tokensAfter?: number;
  // Plan events (Phase 2)
  goal?: string;
  steps?: Array<{ id: string; description: string; toolName: string; status: string }>;
  stepId?: string;
  status?: string;      // Step status for plan_step_update events
  summary?: string;
  succeeded?: number;
  failed?: number;
  total?: number;
  description?: string;
  result?: string;
}

export interface TTSRequest {
  text: string;
  voiceId?: string;
  speed?: number;
}

export interface STTResult {
  text: string;
  confidence: number;
  language?: string;
}

export interface ImageGenRequest {
  prompt: string;
  choomId?: string;
  settings?: Partial<ImageGenerationSettings>;
}

export interface ImageGenResponse {
  imageUrl: string;
  seed: number;
  settings: ImageGenerationSettings;
}

// ============================================================================
// Memory Types (matching memory server API)
// ============================================================================

export interface Memory {
  id: string;
  title: string;
  content: string;
  timestamp: string;
  tags: string[];
  importance: number;
  memory_type: MemoryType;
  metadata: Record<string, unknown>;
  companion_id?: string;
  relevance_score?: number;
  match_type?: 'semantic' | 'semantic_fallback' | 'structured';
}

export type MemoryType = 'conversation' | 'fact' | 'preference' | 'event' | 'task' | 'ephemeral' | 'relationship';

export interface MemorySearchRequest {
  query: string;
  limit?: number;
  companion_id?: string;
}

export interface MemoryStoreRequest {
  title: string;
  content: string;
  tags?: string[];
  importance?: number;
  memory_type?: MemoryType;
  companion_id?: string;
}

export interface MemoryStats {
  total_memories: number;
  memory_types: number;
  avg_importance: number;
  oldest_memory: string | null;
  newest_memory: string | null;
  type_breakdown: Record<string, number>;
  storage_size_mb: number;
  sqlite_size_mb: number;
  chroma_size_mb: number;
}

// ============================================================================
// Weather Types
// ============================================================================

export interface WeatherData {
  location: string;
  temperature: number;
  feelsLike: number;
  humidity: number;
  description: string;
  icon: string;
  windSpeed: number;
  windDirection: string;
  visibility: number;
  pressure: number;
  sunrise: string;
  sunset: string;
  updatedAt: string;
}

export interface ForecastEntry {
  datetime: string;
  temperature: number;
  feelsLike: number;
  humidity: number;
  description: string;
  icon: string;
  pop: number; // probability of precipitation (0-1)
  windSpeed: number;
  windDirection: string;
  rain?: number; // mm in 3h
  snow?: number; // mm in 3h
}

export interface ForecastData {
  location: string;
  entries: ForecastEntry[];
  updatedAt: string;
}

export interface WorkspaceSettings {
  rootPath: string;
  maxFilesPerSession: number;
  maxFileSizeKB: number;
  allowedExtensions: string[];
}

// ============================================================================
// Search Types
// ============================================================================

export interface SearchResult {
  title: string;
  url: string;
  snippet: string;
  publishedDate?: string;
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
  totalResults: number;
}

// ============================================================================
// Time Context Types
// ============================================================================

export interface TimeContext {
  currentTime: string;
  currentDate: string;
  dayOfWeek: string;
  timeOfDay: 'morning' | 'afternoon' | 'evening' | 'night';
  season: 'spring' | 'summer' | 'fall' | 'winter';
  timezone: string;
  formattedDateTime: string;
}

// ============================================================================
// Tool Definitions
// ============================================================================

export interface ToolDefinition {
  name: string;
  description: string;
  parameters: {
    type: 'object';
    properties: Record<string, ToolParameterDefinition>;
    required?: string[];
  };
}

export interface ToolParameterDefinition {
  type: 'string' | 'number' | 'boolean' | 'array' | 'object';
  description: string;
  enum?: string[];
  items?: { type: string; items?: { type: string }; properties?: Record<string, ToolParameterDefinition>; required?: string[] };
  default?: unknown;
}

// ============================================================================
// UI State Types
// ============================================================================

export interface UIState {
  isSidebarOpen: boolean;
  isSettingsOpen: boolean;
  isRecording: boolean;
  isMuted: boolean;
  isGeneratingImage: boolean;
  activeSettingsTab: SettingsTab;
  activeLiveChoomId: string | null;
}

export type SettingsTab = 'llm' | 'audio' | 'image' | 'memory' | 'search' | 'weather' | 'appearance' | 'scheduled' | 'heartbeat' | 'vision' | 'projects' | 'followups' | 'bridgelog';

// ============================================================================
// Form Types
// ============================================================================

export interface ChoomFormData {
  name: string;
  description: string;
  avatarUrl: string;
  systemPrompt: string;
  voiceId: string;
  llmModel: string;
  llmEndpoint: string;
}

// ============================================================================
// Error Types
// ============================================================================

export interface APIError {
  code: string;
  message: string;
  details?: Record<string, unknown>;
}

export class ChoomError extends Error {
  constructor(
    message: string,
    public code: string,
    public details?: Record<string, unknown>
  ) {
    super(message);
    this.name = 'ChoomError';
  }
}

// ============================================================================
// Log Types
// ============================================================================

export type LogLevel = 'info' | 'success' | 'warning' | 'error';
export type LogCategory = 'llm' | 'tts' | 'stt' | 'image' | 'memory' | 'agent' | 'system';

export interface LogEntry {
  id: string;
  timestamp: Date;
  level: LogLevel;
  category: LogCategory;
  title: string;
  message: string;
  details?: Record<string, unknown>;
  duration?: number; // milliseconds
  unsaved?: boolean; // this page's own entry, not yet seen among the saved rows (lib/log-merge.ts)
}

// ============================================================================
// Utility Types
// ============================================================================

export type DeepPartial<T> = {
  [P in keyof T]?: T[P] extends object ? DeepPartial<T[P]> : T[P];
};

export type AsyncState<T> =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; error: Error };

// ============================================================================
// Avatar Types
// ============================================================================

export interface AvatarExpression {
  name: string;
  weights: Record<string, number>;     // morph_target → weight
  triggerKeyword?: string;             // auto-trigger on this word in response
}

