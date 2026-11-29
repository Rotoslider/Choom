// Skill Registry
// Loads, caches, and indexes all skills from core/, custom/, external/ directories.
// Provides progressive disclosure (Level 1/2/3) and tool dispatch.

import * as fs from 'fs';
import * as path from 'path';
import type { ToolDefinition } from './types';
import type { SkillMetadata, LoadedSkill, BaseSkillHandler } from './skill-handler';

// createRequire for loading custom skill files at runtime.
// Turbopack compiles server code as ESM where bare `require` is not defined.
import { createRequire } from 'module';
import { pathToFileURL } from 'url';
// CJS contexts (jest/ts-jest) cannot even PARSE `import.meta`, so it is only
// referenced through eval — ESM/Turbopack evaluates it, jest falls back to
// __filename. Bare `require` is unavailable under the Turbopack ESM build.
// Turbopack rewrites __filename to a virtual "/ROOT/lib/…" path, so a
// require anchored there walks /ROOT → / and never finds node_modules
// ("Cannot find module 'esbuild'" for every custom skill, 2026-09-16).
// Anchor on the app root instead — absolute skill-file paths resolve the same
// from either base, and node_modules is found from process.cwd().
const appRootAnchor = path.join(process.cwd(), 'package.json');
const nodeRequire = createRequire(
  fs.existsSync(appRootAnchor)
    ? appRootAnchor
    : (typeof __filename !== 'undefined' && __filename)
      || pathToFileURL(eval('import.meta.url') as string).href,
);

// ============================================================================
// Skill Registry Singleton
// ============================================================================

let registryInstance: SkillRegistry | null = null;

export function getSkillRegistry(): SkillRegistry {
  if (!registryInstance) {
    registryInstance = new SkillRegistry();
  }
  return registryInstance;
}

// Reset for testing
export function resetSkillRegistry(): void {
  registryInstance = null;
}

// ============================================================================
// YAML Frontmatter Parser (minimal — avoids external dependency)
// ============================================================================

function parseYAMLFrontmatter(content: string): { frontmatter: Record<string, unknown>; body: string } {
  const match = content.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!match) {
    return { frontmatter: {}, body: content };
  }

  const yamlStr = match[1];
  const body = match[2];

  // Minimal YAML parser for flat key-value pairs and arrays
  const frontmatter: Record<string, unknown> = {};
  const lines = yamlStr.split('\n');
  let currentKey = '';
  let currentArray: string[] | null = null;

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;

    // Array item
    if (trimmed.startsWith('- ') && currentArray !== null) {
      currentArray.push(trimmed.slice(2).trim());
      continue;
    }

    // Save pending array
    if (currentArray !== null) {
      frontmatter[currentKey] = currentArray;
      currentArray = null;
    }

    // Key-value pair
    const kvMatch = trimmed.match(/^(\w+)\s*:\s*(.*)$/);
    if (kvMatch) {
      const key = kvMatch[1];
      const value = kvMatch[2].trim();

      if (value === '' || value === '[]') {
        // Could be start of array or empty value
        currentKey = key;
        currentArray = [];
      } else if (value.startsWith('[') && value.endsWith(']')) {
        // Inline array: [item1, item2]
        frontmatter[key] = value.slice(1, -1).split(',').map(s => s.trim()).filter(Boolean);
      } else {
        // Scalar value — strip quotes
        frontmatter[key] = value.replace(/^["']|["']$/g, '');
      }
    }
  }

  // Save final pending array
  if (currentArray !== null) {
    frontmatter[currentKey] = currentArray;
  }

  return { frontmatter, body };
}

// ============================================================================
// SkillRegistry Class
// ============================================================================

export class SkillRegistry {
  private skills: Map<string, LoadedSkill> = new Map();
  private toolIndex: Map<string, string> = new Map(); // toolName → skillName
  private loaded = false;
  private skillsRoot: string;

  constructor(skillsRoot?: string) {
    // Default: skills/ directory relative to the nextjs-app root
    this.skillsRoot = skillsRoot || path.join(process.cwd(), 'skills');
  }

  // ========================================================================
  // Loading
  // ========================================================================

  /**
   * Load all skills from core/, custom/, external/ directories.
   * Called lazily on first access. Skips skills already pre-registered
   * (e.g., core skills registered via loadCoreSkills()) to preserve
   * their working handlers.
   */
  async loadAll(): Promise<void> {
    if (this.loaded) return;

    const dirs = ['core', 'custom', 'external'] as const;
    for (const dir of dirs) {
      const dirPath = path.join(this.skillsRoot, dir);
      if (!fs.existsSync(dirPath)) continue;

      const entries = fs.readdirSync(dirPath, { withFileTypes: true });
      for (const entry of entries) {
        if (!entry.isDirectory()) continue;
        // Skip skills that are already registered (e.g., pre-registered core skills
        // with working handlers — filesystem reload would overwrite with null handlers)
        if (this.skills.has(entry.name)) continue;
        try {
          await this.loadSkill(path.join(dirPath, entry.name), dir);
        } catch (err) {
          console.warn(`[SkillRegistry] Failed to load skill ${entry.name}:`, err instanceof Error ? err.message : err);
        }
      }
    }

    this.loaded = true;
    console.log(`[SkillRegistry] Loaded ${this.skills.size} skills with ${this.toolIndex.size} tools`);
  }

  /**
   * Load a single skill from a directory.
   */
  private async loadSkill(skillPath: string, type: 'core' | 'custom' | 'external'): Promise<void> {
    // Read SKILL.md
    const skillMdPath = path.join(skillPath, 'SKILL.md');
    if (!fs.existsSync(skillMdPath)) {
      throw new Error(`Missing SKILL.md in ${skillPath}`);
    }
    const skillMdContent = fs.readFileSync(skillMdPath, 'utf-8');
    const { frontmatter, body } = parseYAMLFrontmatter(skillMdContent);

    // Build metadata
    const metadata: SkillMetadata = {
      name: (frontmatter.name as string) || path.basename(skillPath),
      description: (frontmatter.description as string) || '',
      version: (frontmatter.version as string) || '1.0.0',
      author: (frontmatter.author as string) || 'system',
      tools: (frontmatter.tools as string[]) || [],
      dependencies: (frontmatter.dependencies as string[]) || [],
      type,
      enabled: true,
      path: skillPath,
    };

    // Load tool definitions — prefer .js (transpiled) over .ts (needs build-time)
    let toolDefinitions: ToolDefinition[] = [];
    const toolsJsPath = path.join(skillPath, 'tools.js');
    const toolsPath = path.join(skillPath, 'tools.ts');
    if (fs.existsSync(toolsJsPath)) {
      try {
        // For custom/external skills outside the project tree, nodeRequire fails
        // under Turbopack. Read the file and parse the JSON array directly.
        const toolsSrc = fs.readFileSync(toolsJsPath, 'utf-8');
        const jsonMatch = toolsSrc.match(/=\s*(\[[\s\S]*\])\s*;?\s*$/);
        if (jsonMatch) {
          toolDefinitions = JSON.parse(jsonMatch[1]) as ToolDefinition[];
        } else {
          // Fallback to nodeRequire for in-project files
          const toolsModule = nodeRequire(toolsJsPath) as { tools?: ToolDefinition[]; default?: ToolDefinition[] };
          toolDefinitions = toolsModule.tools || toolsModule.default || [];
        }
      } catch (err) {
        console.warn(`[SkillRegistry] Cannot load ${toolsJsPath}:`, err instanceof Error ? err.message : err);
      }
    } else if (fs.existsSync(toolsPath)) {
      try {
        const toolsModule = await import(/* webpackIgnore: true */ /* turbopackIgnore: true */ toolsPath);
        toolDefinitions = toolsModule.tools || toolsModule.default || [];
      } catch {
        console.warn(`[SkillRegistry] Cannot import ${toolsPath} — tools will be loaded via pre-registration`);
      }
    }

    // Create a lazy handler that defers require() to first actual use.
    // At load time, nodeRequire fails for files outside the project tree
    // because Turbopack can't resolve their transitive .ts imports.
    // At request time, the runtime is fully active and can resolve them.
    const handlerJsPath = path.join(skillPath, 'handler.js');
    const handlerTsPath = path.join(skillPath, 'handler.ts');
    const hasHandlerJs = fs.existsSync(handlerJsPath);
    const hasHandlerTs = fs.existsSync(handlerTsPath);
    const skillToolNames = metadata.tools;
    const skillName = metadata.name;
    let cachedHandler: BaseSkillHandler | null = null;

    const handler: BaseSkillHandler = {
      canHandle: (toolName: string) => skillToolNames.includes(toolName),
      execute: async (toolCall, ctx) => {
        // Lazy-load on first call
        if (!cachedHandler) {
          if (hasHandlerJs) {
            try {
              const handlerModule = nodeRequire(handlerJsPath);
              const HandlerClass = handlerModule.default || Object.values(handlerModule).find(
                (v: unknown) => typeof v === 'function' && (v as { prototype: Record<string, unknown> }).prototype?.execute
              );
              if (HandlerClass && typeof HandlerClass === 'function') {
                cachedHandler = new (HandlerClass as new () => BaseSkillHandler)();
                console.log(`[SkillRegistry] Lazy-loaded handler for ${skillName}`);
              }
            } catch (err) {
              console.warn(`[SkillRegistry] Cannot lazy-load handler.js for ${skillName}:`, err instanceof Error ? err.message : err);
            }
          } else if (hasHandlerTs) {
            try {
              const handlerModule = await import(/* webpackIgnore: true */ /* turbopackIgnore: true */ handlerTsPath);
              const HandlerClass = handlerModule.default || Object.values(handlerModule).find(
                (v: unknown) => typeof v === 'function' && (v as { prototype: Record<string, unknown> }).prototype?.execute
              );
              if (HandlerClass && typeof HandlerClass === 'function') {
                cachedHandler = new (HandlerClass as new () => BaseSkillHandler)();
                console.log(`[SkillRegistry] Lazy-loaded handler.ts for ${skillName}`);
              }
            } catch (err) {
              console.warn(`[SkillRegistry] Cannot lazy-load handler.ts for ${skillName}:`, err instanceof Error ? err.message : err);
            }
          }
        }
        if (cachedHandler) {
          return cachedHandler.execute(toolCall, ctx);
        }
        return {
          toolCallId: toolCall.id,
          name: toolCall.name,
          result: null,
          error: `Handler for skill "${skillName}" could not be loaded.`,
        };
      },
    } as BaseSkillHandler;

    // Build loaded skill
    const skill: LoadedSkill = {
      metadata,
      fullDoc: body,
      toolDefinitions,
      handler: handler!,
    };

    this.skills.set(metadata.name, skill);

    // Build tool index
    for (const toolDef of toolDefinitions) {
      this.toolIndex.set(toolDef.name, metadata.name);
    }
    // Also index from frontmatter tool names (in case toolDefinitions aren't loaded yet)
    for (const toolName of metadata.tools) {
      if (!this.toolIndex.has(toolName)) {
        this.toolIndex.set(toolName, metadata.name);
      }
    }
    this.invalidateNormalizedIndex();
  }

  // ========================================================================
  // Pre-registration (for build-time loading in Next.js)
  // ========================================================================

  /**
   * Register a skill directly (used when dynamic import isn't available).
   * This is the preferred method during Phase 0/1 to avoid runtime import issues.
   */
  registerSkill(
    metadata: SkillMetadata,
    fullDoc: string,
    toolDefinitions: ToolDefinition[],
    handler: BaseSkillHandler
  ): void {
    const skill: LoadedSkill = { metadata, fullDoc, toolDefinitions, handler };
    this.skills.set(metadata.name, skill);

    for (const toolDef of toolDefinitions) {
      this.toolIndex.set(toolDef.name, metadata.name);
    }
    for (const toolName of metadata.tools) {
      if (!this.toolIndex.has(toolName)) {
        this.toolIndex.set(toolName, metadata.name);
      }
    }
    this.invalidateNormalizedIndex();
  }

  // ========================================================================
  // Progressive Disclosure
  // ========================================================================

  /**
   * Level 1: One-line summaries for system prompt (~100 tokens each).
   * Sent with every request.
   */
  getLevel1Summaries(): string {
    const lines: string[] = [];
    this.skills.forEach((skill) => {
      if (!skill.metadata.enabled) return;
      const toolList = skill.metadata.tools.map(t => `\`${t}\``).join(', ');
      lines.push(`- **${skill.metadata.name}**: ${skill.metadata.description} [${toolList}]`);
    });
    return lines.join('\n');
  }

  /**
   * Level 2: Full SKILL.md body for a specific skill.
   * Injected when the skill is triggered.
   */
  getLevel2Doc(skillName: string): string {
    const skill = this.skills.get(skillName);
    return skill?.fullDoc || '';
  }

  /**
   * Level 3: Reference file content from skill directory.
   */
  async getLevel3Reference(skillName: string, fileName: string): Promise<string> {
    const skill = this.skills.get(skillName);
    if (!skill) return '';

    const refPath = path.join(skill.metadata.path, 'reference', fileName);
    if (!fs.existsSync(refPath)) return '';

    return fs.readFileSync(refPath, 'utf-8');
  }

  // ========================================================================
  // Tool Dispatch
  // ========================================================================

  /**
   * Get the loaded skill that handles a specific tool.
   */
  getSkillForTool(toolName: string): LoadedSkill | undefined {
    const skillName = this.toolIndex.get(toolName);
    if (!skillName) return undefined;

    const skill = this.skills.get(skillName);
    if (!skill?.metadata.enabled) return undefined;

    return skill;
  }

  /**
   * Get all tool definitions from all enabled skills.
   */
  getAllToolDefinitions(): ToolDefinition[] {
    const tools: ToolDefinition[] = [];
    this.skills.forEach((skill) => {
      if (!skill.metadata.enabled) return;
      tools.push(...skill.toolDefinitions);
    });
    return tools;
  }

  /**
   * Get all loaded skill names.
   */
  getSkillNames(): string[] {
    return Array.from(this.skills.keys());
  }

  /**
   * Get a loaded skill by name.
   */
  getSkill(skillName: string): LoadedSkill | undefined {
    return this.skills.get(skillName);
  }

  /**
   * Check if the registry has been loaded.
   */
  isLoaded(): boolean {
    return this.loaded;
  }

  /**
   * Get total tool count.
   */
  getToolCount(): number {
    return this.toolIndex.size;
  }

  // ========================================================================
  // Skill Matching (for progressive disclosure Level 2 injection)
  // ========================================================================

  /**
   * Match user message against skill descriptions and tool names.
   * Returns the top N most relevant skills for Level 2 doc injection.
   */
  matchSkills(userMessage: string, maxResults: number = 3): LoadedSkill[] {
    const msgLower = userMessage.toLowerCase();
    const scored: { skill: LoadedSkill; score: number }[] = [];

    this.skills.forEach((skill) => {
      if (!skill.metadata.enabled) return;
      let score = 0;

      // Tool names mentioned in the message are a STRONG signal (+10 each form).
      for (const toolName of skill.metadata.tools) {
        if (msgLower.includes(toolName.replace(/_/g, ' '))) score += 10;
        if (msgLower.includes(toolName)) score += 10;
      }

      // Description keywords are a WEAK signal. Count DISTINCT word hits and
      // cap the contribution — one incidental overlap ("control", "assistant",
      // "play") used to give music-assistant score ≥1 and with it a Level-2
      // doc injection into completely unrelated conversations, which then
      // self-reinforced as soon as anyone mentioned the misfire.
      const descWords = [...new Set(skill.metadata.description.toLowerCase().split(/\s+/))]
        .filter(w => w.length > 3);
      const descHits = descWords.filter(w => msgLower.includes(w)).length;
      score += Math.min(descHits, 2);

      // Keyword-based pattern matching for common intents
      const patterns: [RegExp, string[]][] = [
        [/\b(remember|memory|recall|forgot|memories)\b/i, ['memory-management']],
        [/\b(image|picture|photo|selfie|portrait|draw|generate)\b/i, ['image-generation']],
        [/\b(search|look up|find out|google)\b/i, ['web-searching']],
        [/\b(weather|temperature|forecast|rain|wind|humid)\b/i, ['weather-forecasting']],
        [/\b(calendar|(?:my |the |check |what'?s (?:on )?(?:my )?)schedule|(?:book|cancel|reschedule) (?:a |an |the )?(?:meeting|appointment))\b/i, ['google-calendar']],
        [/\b(task|todo|list|groceries|shopping)\b/i, ['google-tasks']],
        [/\b(spreadsheet|sheet|budget|tracker|csv)\b/i, ['google-sheets']],
        [/\b(document|doc|report|letter|write)\b/i, ['google-docs']],
        [/\b(drive|upload|download|backup|cloud)\b/i, ['google-drive']],
        [/\b(file|folder|workspace|project|save|read)\b/i, ['workspace-files']],
        [/\b(music|songs?|tracks?|albums?|playlists?|spotify|radio|speakers?)\b|\bplay (?:some |the |a )?(?:music|jazz|song|songs|playlist|track|album|artist|radio|lofi|classical|rock|pop)\b|\b(now playing|pause|resume|skip track|shuffle)\b/i, ['music-assistant']],
        [/\b(scrape|download|web image|page images)\b/i, ['web-scraping']],
        [/\b(analyze|vision|look at|describe image|examine)\b/i, ['image-analysis']],
        [/\b(code|python|node|execute|run|sandbox|pip|npm|background|jobs?|long.?running)\b/i, ['code-execution']],
        [/\b(notify|notification|signal|alert)\b/i, ['notifications']],
        [/\b(remind|reminder|alarm)\b/i, ['reminders']],
        [/\b(home assistant|smart home|lights?|switch|sensor|thermostat|heater|motion|door|window|fan|climate|turn on|turn off|brightness|hvac|camera|snapshot|ptz|preset|driveway cam|garage cam)\b/i, ['home-assistant']],
        [/\b(music|song|track|album|playlist|spotify|radio|now playing|pause|resume|skip track|shuffle|turn (?:the )?music)\b/i, ['music-assistant']],
        [/\b(email|gmail|inbox|send email|draft|compose)\b/i, ['google-gmail']],
        [/\b(contacts?|phone number|address book)\b/i, ['google-contacts']],
        [/\b(youtube|video|channel|playlist)\b/i, ['google-youtube']],
        [/\b(plan|multi.?step|step.?by.?step|break.?down)\b/i, ['plan-mode']],
        [/\b(looking[\s-]?glass|hologram|on the glass|dance|dancing|twirl|curtsy|closet|wardrobe|outfits?|wish ?list)\b/i, ['looking-glass']],
        [/\b(freecad|\bcad\b|3d\s?print|3d\s?model|stl|fcstd|solidworks|bracket|parametric|design (?:a |the )?part|model (?:a |the )?part)\b/i, ['freecad']],
      ];

      for (const [pattern, skillNames] of patterns) {
        if (pattern.test(msgLower) && skillNames.includes(skill.metadata.name)) {
          score += 5;
        }
      }

      if (score >= 5) {
        // Relevance floor: pattern matches (+5) and tool-name mentions (+10)
        // qualify; description-word overlap alone maxes out at +2 and must
        // NEVER reach injection on its own.
        scored.push({ skill, score });
      }
    });

    return scored
      .sort((a, b) => b.score - a.score)
      .slice(0, maxResults)
      .map(s => s.skill);
  }

  // ========================================================================
  // Hot Reload
  // ========================================================================

  /**
   * Reload a specific skill by name.
   */
  async reloadSkill(skillName: string): Promise<void> {
    const existing = this.skills.get(skillName);
    if (!existing) {
      throw new Error(`Skill ${skillName} not found`);
    }

    // Remove old tool index entries
    for (const toolName of existing.metadata.tools) {
      this.toolIndex.delete(toolName);
    }
    for (const toolDef of existing.toolDefinitions) {
      this.toolIndex.delete(toolDef.name);
    }

    // Reload
    this.skills.delete(skillName);
    this.invalidateNormalizedIndex();
    await this.loadSkill(existing.metadata.path, existing.metadata.type);
  }

  /**
   * Enable or disable a skill.
   */
  setEnabled(skillName: string, enabled: boolean): void {
    const skill = this.skills.get(skillName);
    if (skill) {
      skill.metadata.enabled = enabled;
    }
  }

  /**
   * Unregister a skill and remove all its tool index entries.
   */
  unregisterSkill(skillName: string): boolean {
    const skill = this.skills.get(skillName);
    if (!skill) return false;

    // Remove tool index entries
    for (const toolDef of skill.toolDefinitions) {
      this.toolIndex.delete(toolDef.name);
    }
    for (const toolName of skill.metadata.tools) {
      if (this.toolIndex.get(toolName) === skillName) {
        this.toolIndex.delete(toolName);
      }
    }

    this.skills.delete(skillName);
    return true;
  }

  // ========================================================================
  // Fuzzy Tool Name Resolution
  // ========================================================================

  private normalizedIndex: Map<string, string> | null = null;

  private buildNormalizedIndex(): Map<string, string> {
    if (this.normalizedIndex) return this.normalizedIndex;
    const idx = new Map<string, string>();
    this.toolIndex.forEach((_skillName, toolName) => {
      const norm = toolName.replace(/[-_]/g, '').toLowerCase();
      // Only store if unambiguous (first writer wins; collision → delete)
      if (idx.has(norm)) {
        idx.set(norm, ''); // empty = ambiguous
      } else {
        idx.set(norm, toolName);
      }
    });
    this.normalizedIndex = idx;
    return idx;
  }

  invalidateNormalizedIndex(): void {
    this.normalizedIndex = null;
  }

  /**
   * Resolve a tool name that may be misspelled, hyphenated, camelCased, etc.
   * Returns the correct tool name or null if no confident match.
   *
   * Tiers (checked in order, first match wins):
   *   0. Exact match (identity — fast path)
   *   1. Deterministic transforms: hyphen↔underscore, camelCase→snake_case
   *   2. Normalized comparison: strip all hyphens/underscores, lowercase
   *   3. Levenshtein distance ≤ 30% of name length (min 1, max 5), unique winner
   */
  resolveToolName(name: string): string | null {
    // Tier 0: exact
    if (this.toolIndex.has(name)) return name;

    // Tier 1: deterministic transforms
    const candidates = new Set<string>();
    candidates.add(name.replace(/-/g, '_'));                               // hyphen→underscore
    candidates.add(name.replace(/_/g, '-'));                               // underscore→hyphen
    candidates.add(name.replace(/[A-Z]/g, l => `_${l.toLowerCase()}`));   // camelCase→snake_case
    candidates.add(name.replace(/[A-Z]/g, l => `-${l.toLowerCase()}`));   // camelCase→kebab-case
    // Also try stripping common prefixes models sometimes prepend
    for (const prefix of ['tool_', 'tools.', 'skill_', 'fn_']) {
      if (name.startsWith(prefix)) {
        candidates.add(name.slice(prefix.length));
      }
    }
    const candidateArr = Array.from(candidates);
    for (const c of candidateArr) {
      if (c !== name && this.toolIndex.has(c)) {
        console.log(`   🔧 Fuzzy tool resolve (tier 1): "${name}" → "${c}"`);
        return c;
      }
    }

    // Tier 2: normalized (strip hyphens/underscores, lowercase)
    const normIdx = this.buildNormalizedIndex();
    const normName = name.replace(/[-_]/g, '').toLowerCase();
    const t2match = normIdx.get(normName);
    if (t2match) {
      console.log(`   🔧 Fuzzy tool resolve (tier 2): "${name}" → "${t2match}"`);
      return t2match;
    }

    // Tier 2b: skill-name-to-tool — models often use the skill directory name
    // (e.g. "image-generation") instead of the actual tool name ("generate_image").
    // When matched, pick the first tool (primary action) in the skill's definition.
    const normForSkill = name.replace(/[-_]/g, '').toLowerCase();
    let tier2bMatch: string | null = null;
    this.skills.forEach((skill) => {
      if (tier2bMatch || !skill.metadata.enabled) return;
      const skillNorm = skill.metadata.name.replace(/[-_]/g, '').toLowerCase();
      if (skillNorm === normForSkill && skill.toolDefinitions.length > 0) {
        tier2bMatch = skill.toolDefinitions[0].name;
        console.log(`   🔧 Fuzzy tool resolve (tier 2b, skill "${skill.metadata.name}"): "${name}" → "${tier2bMatch}"`);
      }
    });
    if (tier2bMatch) return tier2bMatch;

    // Tier 2c: word-reorder — models swap word order (web_search vs search_web)
    const nameWords = name.toLowerCase().split(/[-_]/).filter(Boolean).sort().join('');
    const toolNames = Array.from(this.toolIndex.keys());
    if (nameWords.length >= 4) {
      for (const toolName of toolNames) {
        const toolWords = toolName.toLowerCase().split(/[-_]/).filter(Boolean).sort().join('');
        if (toolWords === nameWords && toolName !== name) {
          console.log(`   🔧 Fuzzy tool resolve (tier 2c, word reorder): "${name}" → "${toolName}"`);
          return toolName;
        }
      }
    }

    // Tier 2d: suffix/substring — models drop namespace prefixes
    // e.g. "write_file" → "workspace_write_file", "search" → "web_search"
    if (name.length >= 6) {
      const normInput = name.toLowerCase().replace(/[-_]/g, '');
      let suffixMatch: string | null = null;
      let suffixAmbiguous = false;
      for (const toolName of toolNames) {
        const normTool = toolName.toLowerCase().replace(/[-_]/g, '');
        if (normTool.endsWith(normInput) && normTool !== normInput) {
          if (suffixMatch) { suffixAmbiguous = true; break; }
          suffixMatch = toolName;
        }
      }
      if (suffixMatch && !suffixAmbiguous) {
        console.log(`   🔧 Fuzzy tool resolve (tier 2d, suffix): "${name}" → "${suffixMatch}"`);
        return suffixMatch;
      }
    }

    // Tier 3: Levenshtein — only when name is at least 4 chars (avoid matching short garbage)
    if (name.length >= 4) {
      const maxDist = Math.min(5, Math.max(1, Math.floor(name.length * 0.3)));
      let bestName: string | null = null;
      let bestDist = maxDist + 1;
      let ambiguous = false;

      for (const toolName of toolNames) {
        // Skip if length difference alone exceeds maxDist
        if (Math.abs(toolName.length - name.length) > maxDist) continue;
        const d = levenshtein(name.toLowerCase(), toolName.toLowerCase());
        if (d < bestDist) {
          bestDist = d;
          bestName = toolName;
          ambiguous = false;
        } else if (d === bestDist && toolName !== bestName) {
          ambiguous = true;
        }
      }

      if (bestName && bestDist <= maxDist && !ambiguous) {
        console.log(`   🔧 Fuzzy tool resolve (tier 3, dist=${bestDist}): "${name}" → "${bestName}"`);
        return bestName;
      }
    }

    return null;
  }
}

function levenshtein(a: string, b: string): number {
  const la = a.length, lb = b.length;
  if (la === 0) return lb;
  if (lb === 0) return la;

  let prev = Array.from({ length: lb + 1 }, (_, i) => i);
  for (let i = 1; i <= la; i++) {
    const curr = [i];
    for (let j = 1; j <= lb; j++) {
      curr[j] = a[i - 1] === b[j - 1]
        ? prev[j - 1]
        : 1 + Math.min(prev[j - 1], prev[j], curr[j - 1]);
    }
    prev = curr;
  }
  return prev[lb];
}
