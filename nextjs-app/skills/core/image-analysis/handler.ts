import { BaseSkillHandler, SkillHandlerContext } from '@/lib/skill-handler';
import type { ToolCall, ToolResult, VisionSettings, LLMProviderConfig, VisionModelProfile } from '@/lib/types';
import { VisionService } from '@/lib/vision-service';
import { findVisionProfile } from '@/lib/model-profiles';
import prisma from '@/lib/db';
import { WORKSPACE_ROOT } from '@/lib/config';
import { withGateLayout } from '@/lib/gate-view';
import * as fs from 'fs';
import * as path from 'path';

const TOOL_NAMES = new Set([
  'analyze_image',
]);

export default class ImageAnalysisHandler extends BaseSkillHandler {
  canHandle(toolName: string): boolean {
    return TOOL_NAMES.has(toolName);
  }

  async execute(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    switch (toolCall.name) {
      case 'analyze_image':
        return this.analyzeImage(toolCall, ctx);
      default:
        return this.error(toolCall, `Unknown image-analysis tool: ${toolCall.name}`);
    }
  }

  private async analyzeImage(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    try {
      // GUI settings persist server-side in bridge-config.json. Requests
      // that carry no client settings (delegation, cron, heartbeat) must
      // still honor what the user set in the GUI — bridge-config is the
      // authority for them; VISION_ENDPOINT env is a bootstrap default,
      // not an override. (2026-08-09: delegated vision silently ran on a
      // stale env endpoint whose server answered with a different model.)
      let bridgeCfg: Record<string, unknown> = {};
      try {
        const bridgePath = path.join(process.cwd(), 'services', 'signal-bridge', 'bridge-config.json');
        if (fs.existsSync(bridgePath)) {
          bridgeCfg = JSON.parse(fs.readFileSync(bridgePath, 'utf-8'));
        }
      } catch { /* ignore */ }
      const visionCfg = (ctx.settings?.vision as Record<string, unknown>)
        || (bridgeCfg.vision as Record<string, unknown>) || {};
      const visionProviderId = visionCfg.visionProviderId as string | undefined;
      let visionApiKey = visionCfg.apiKey as string | undefined;
      let visionEndpoint = (visionCfg.endpoint as string) || process.env.VISION_ENDPOINT || 'http://localhost:1234';

      const visionProviders: LLMProviderConfig[] =
        (ctx.settings?.providers as LLMProviderConfig[])
        || (bridgeCfg.providers as LLMProviderConfig[]) || [];
      if (visionProviderId && visionProviders.length > 0) {
        const visionProvider = visionProviders.find(
          (p: LLMProviderConfig) => p.id === visionProviderId
        );
        if (visionProvider) {
          if (visionProvider.apiKey) {
            visionApiKey = visionProvider.apiKey;
          }
          if (visionProvider.endpoint) {
            visionEndpoint = visionProvider.endpoint.replace(/\/v1\/?$/, '');
          }
        } else {
          console.warn(`   ⚠️  Vision provider "${visionProviderId}" not found in ${visionProviders.length} providers (available: ${visionProviders.map((p: LLMProviderConfig) => p.id).join(', ')}). Falling back to endpoint: ${visionEndpoint}`);
        }
      }

      // Vision model: fall back to LLM model (multimodal models support vision natively)
      const rawVisionModel = visionCfg.model as string;
      const fallbackModel = ((ctx.settings?.llm as Record<string, unknown>)?.model as string)
        || ((bridgeCfg.llm as Record<string, unknown>)?.model as string)
        || 'qwen2.5-7b-instruct';
      const visionModel = (rawVisionModel && rawVisionModel !== 'vision-model')
        ? rawVisionModel
        : fallbackModel;

      const visionSettings: VisionSettings = {
        endpoint: visionEndpoint,
        model: visionModel,
        maxTokens: visionCfg.maxTokens as number || 1024,
        temperature: visionCfg.temperature as number || 0.3,
        apiKey: visionApiKey,
      };
      console.log(`   👁️  Vision config: model=${visionModel}, endpoint=${visionEndpoint}, provider=${visionProviderId || 'none'}, hasApiKey=${!!visionApiKey}`);

      // Apply vision profile if available
      const userVisionProfiles = (ctx.settings?.visionProfiles as VisionModelProfile[]) || [];
      const visionProfile = findVisionProfile(visionModel, userVisionProfiles);
      let visionMaxDimension: number | undefined;
      let visionMaxSizeBytes: number | undefined;
      if (visionProfile) {
        if (visionProfile.maxTokens !== undefined) visionSettings.maxTokens = visionProfile.maxTokens;
        if (visionProfile.temperature !== undefined) visionSettings.temperature = visionProfile.temperature;
        visionMaxDimension = visionProfile.customImageSize ? visionProfile.maxImageDimension : undefined; // else the model's own size
        visionMaxSizeBytes = visionProfile.maxImageSizeBytes;
        console.log(`   👁️  Vision profile applied: "${visionProfile.label || visionProfile.modelId}" (maxDim=${visionMaxDimension}, maxSize=${visionMaxSizeBytes ? Math.round(visionMaxSizeBytes / 1024 / 1024) + 'MB' : 'default'})`);
      }

      // Models reach for path / file_path / image / url instead of the schema
      // names, and the vision service then answered "One of imagePath,
      // imageUrl, or imageBase64 is required" — a blank wall that names
      // internal fields the model can't pass (doctor, 2026-09-15). Fold the
      // synonyms in first.
      const a = toolCall.arguments;
      for (const k of ['path', 'file_path', 'filepath', 'image', 'file', 'workspace_path', 'imagePath']) {
        if (!a.image_path && typeof a[k] === 'string' && (a[k] as string).trim()) { a.image_path = (a[k] as string).trim(); break; }
      }
      for (const k of ['url', 'imageUrl', 'href']) {
        if (!a.image_url && typeof a[k] === 'string' && (a[k] as string).trim()) { a.image_url = (a[k] as string).trim(); break; }
      }
      if (!a.image_path && !a.image_url && !a.image_base64 && !a.image_id) {
        return this.error(toolCall, 'analyze_image needs an image: pass image_path="<workspace file such as selfies_genesis/images/x.png>", image_url="https://…", or image_id="<id from generate_image>". None of those was given.');
      }

      // If image_id is provided, look up the generated image from the database
      let imageBase64 = toolCall.arguments.image_base64 as string | undefined;
      // A small model put a workspace path in image_id ("selfies_genesis/…jpg")
      // and got "Image id not found" (2026-09-12). A path is a path.
      if (typeof toolCall.arguments.image_id === 'string' && !toolCall.arguments.image_path
          && /[\/\\]|\.(png|jpe?g|webp|gif)$/i.test(toolCall.arguments.image_id)) {
        toolCall.arguments.image_path = toolCall.arguments.image_id;
        delete toolCall.arguments.image_id;
      }
      if (toolCall.arguments.image_id && !imageBase64) {
        const imageId = toolCall.arguments.image_id as string;
        try {
          const genImage = await prisma.generatedImage.findUnique({
            where: { id: imageId },
          });
          if (genImage?.imageUrl) {
            const dataUrl = genImage.imageUrl;
            if (dataUrl.startsWith('data:')) {
              imageBase64 = dataUrl.split(',')[1];
            } else {
              imageBase64 = dataUrl;
            }
            console.log(`   👁️  Loaded generated image ${imageId} from DB for analysis`);
          } else {
            // Stale-image-id guard: list current valid IDs for this Choom.
            const recent = await prisma.generatedImage.findMany({
              where: { choomId: ctx.choomId },
              orderBy: { createdAt: 'desc' },
              take: 5,
              select: { id: true, prompt: true },
            });
            const list = recent.length === 0
              ? '(no images have been generated for this Choom yet)'
              : recent.map(r => `  - ${r.id} :: "${(r.prompt || '').slice(0, 60)}"`).join('\n');
            return this.error(
              toolCall,
              `Image id "${imageId}" was not found — it may be from a previous request or was never created. Current valid image ids for this Choom (most recent first):\n${list}\n\nRetry analyze_image with one of these ids, or use image_path / image_url instead.`
            );
          }
        } catch (dbErr) {
          throw new Error(`Failed to load generated image: ${dbErr instanceof Error ? dbErr.message : 'Unknown error'}`);
        }
      }

      // A planner template once resolved image_path to an entire directory
      // listing and the OS answered ENAMETOOLONG (2026-09-12). Refuse anything
      // that is not shaped like one path so the model gets a usable error.
      const rawImagePath = toolCall.arguments.image_path;
      if (typeof rawImagePath === 'string' && (rawImagePath.length > 400 || /[\n\r]/.test(rawImagePath))) {
        return this.error(toolCall, `image_path must be a single workspace path (got ${rawImagePath.length} chars${/[\n\r]/.test(rawImagePath) ? ', multiple lines' : ''}). Pass one file path such as "selfies_genesis/images/rack_day.png".`);
      }

      const visionService = new VisionService({
        ...visionSettings,
        maxImageDimension: visionMaxDimension,
        maxImageSizeBytes: visionMaxSizeBytes,
      });
      const result = await visionService.analyzeImage({
        // A gate camera picture: the vision model gets Donny's layout first (lib/gate-view.ts).
        prompt: withGateLayout(toolCall.arguments.prompt as string | undefined, toolCall.arguments.image_path as string | undefined) as string,
        imagePath: toolCall.arguments.image_path as string | undefined,
        imageUrl: toolCall.arguments.image_url as string | undefined,
        imageBase64: imageBase64,
        mimeType: toolCall.arguments.mime_type as string | undefined,
        region: typeof toolCall.arguments.region === 'string' ? toolCall.arguments.region : undefined,
      }, WORKSPACE_ROOT);

      console.log(`   👁️  Vision analysis complete (${result.model}): ${result.analysis.slice(0, 100)}...`);

      const sent = visionService.lastSent;
      if (sent) console.log(`   👁️  Sent ${sent.width}×${sent.height}${sent.region ? ` (region "${toolCall.arguments.region}")` : ''}, ${sent.sizing}`);
      return this.success(toolCall, {
        success: true,
        analysis: result.analysis,
        model: result.model,
        ...(sent && { looked_at: `${sent.region ? `the region "${toolCall.arguments.region}", ` : 'the whole image, '}${sent.width}×${sent.height} px` }),
      });
    } catch (err) {
      const raw = err instanceof Error ? err.message : 'Unknown error';

      // Never dead-end on a wrong filename. analyze_image was 90 of the 309
      // "not found, no list, no way to find one" errors in the trace corpus:
      // the Choom names an image that does not exist, gets a bare ENOENT,
      // retries the same fantasy path and burns the per-tool cap. In one real
      // case the file was "chant_shadow_afternoon.png" and she asked for
      // "chants_..." — one character off, unrecoverable without a listing.
      // workspace_read_file already solves this; do the same here.
      // Shared with route.ts's own copy of analyze_image — see
      // formatImageNotFoundError. Two implementations of this tool exist and
      // only this one used to list the directory (C-50).
      if (/ENOENT|no such file/i.test(raw)) {
        const wanted = (toolCall.arguments?.image_path as string) || '';
        const { formatImageNotFoundError } = await import('../../../lib/dir-suggest');
        const friendly = await formatImageNotFoundError(wanted);
        if (friendly) {
          console.log(`   🖼️  ${wanted} not found — auto-listed nearest directory`);
          return this.error(toolCall, friendly);
        }
      }

      // "fetch failed" = the vision endpoint is unreachable, not a bad request.
      // Say so, so she stops rewording the prompt and reports the real problem.
      if (/fetch failed|ECONNREFUSED|ETIMEDOUT/i.test(raw)) {
        return this.error(toolCall,
          `Vision service unreachable (${raw}). This is an availability problem, not a bad request — retrying with a different prompt or path will not help. Tell Donny the vision endpoint is down.`);
      }

      // LM Studio reachable but no model loaded: the upstream 400 body says
      // "use the 'lms load' command", which reads like an instruction the
      // Choom should follow — she can't, and the raw JSON blob taught nothing
      // except to retry (Genesis 08-02, 3 rewordings against the same wall).
      // Translate to what it IS: a machine-config problem only Donny can fix.
      if (/No models loaded/i.test(raw)) {
        return this.error(toolCall,
          `Vision model is not loaded on the server (LM Studio has no vision model active). ` +
          `This is a machine configuration problem — no tool call or reworded prompt can fix it. ` +
          `Tell Donny the vision model needs loading, and work from context (image filenames, what was said about them) in the meantime.`);
      }

      console.error('   ❌ Vision error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Vision analysis failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }
}
