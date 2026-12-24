import fs from 'fs';
import path from 'path';
import { BaseSkillHandler, SkillHandlerContext } from '@/lib/skill-handler';
import type { ToolCall, ToolResult } from '@/lib/types';
import { WorkspaceService } from '@/lib/workspace-service';
import ImageAnalysisHandler from '@/skills/core/image-analysis/handler';
import { ProjectService } from '@/lib/project-service';
import { asksForNewProject, chosenProject, pinChatProject } from '@/lib/project-pin';
import { ownFileLimit, overLimitMessage } from '@/lib/own-page';
// Canonical workspace write policy — do NOT shadow it with a local copy.
// A stale private list here silently blocked .lisp writes (Genesis, 2026-08-25)
// even though lib/config.ts allowed them.
import { WORKSPACE_ROOT, WORKSPACE_MAX_FILE_SIZE_KB, WORKSPACE_ALLOWED_EXTENSIONS } from '@/lib/config';

const TOOL_NAMES = new Set([
  'workspace_write_file',
  'workspace_read_file',
  'workspace_list_files',
  'workspace_create_folder',
  'workspace_create_project',
  'workspace_delete_file',
  'workspace_rename_project',
  'workspace_restore_file',
]);

// Top-level shared workspaces. These live at the workspace root and must NOT
// be prefixed by a Choom's selfies_ folder. Chooms repeatedly make the mistake
// of writing `selfies_genesis/sibling_journal/...` — strip the prefix.
const SHARED_TOP_LEVEL_DIRS = new Set([
  'sibling_journal',
  'choom_commons',
]);

/**
 * Workspace files with this exact name (any case), newest first. The sisters
 * name shared files by name alone: REED_RULES.md lives in choom_commons/ and
 * in their campfire room's folder, and on 2026-10-29 Aloy asked for
 * campfire/REED_RULES.md and Eve for tower_cam/notes/REED_RULES.md; the next
 * morning Aloy spent seven rounds of shell find/ls/cat on it. The two copies
 * had drifted apart, so the newest comes first, with its date.
 */
export function findWorkspaceFilesNamed(root: string, name: string, maxResults = 5): Array<{ path: string; size: number; modified: Date }> {
  const want = name.toLowerCase();
  const found: Array<{ path: string; size: number; modified: Date }> = [];
  const queue: Array<{ rel: string; depth: number }> = [{ rel: '', depth: 0 }];
  let budget = 20000; // entries looked at, so a huge tree can't stall a read
  while (queue.length && found.length < maxResults && budget > 0) {
    const { rel, depth } = queue.shift()!;
    let entries: fs.Dirent[];
    try { entries = fs.readdirSync(path.join(root, rel), { withFileTypes: true }); } catch { continue; }
    for (const e of entries) {
      if (--budget <= 0 || found.length >= maxResults) break;
      if (e.name.startsWith('.') || e.name === 'node_modules') continue;
      const childRel = rel ? `${rel}/${e.name}` : e.name;
      if (e.isDirectory()) { if (depth < 5) queue.push({ rel: childRel, depth: depth + 1 }); }
      else if (e.isFile() && e.name.toLowerCase() === want) {
        try {
          const st = fs.statSync(path.join(root, childRel));
          found.push({ path: childRel, size: st.size, modified: st.mtime });
        } catch { /* gone since the listing */ }
      }
    }
  }
  return found.sort((a, b) => b.modified.getTime() - a.modified.getTime());
}

/** One line per file: path, size and when it last changed. */
function describeNamedFiles(files: Array<{ path: string; size: number; modified: Date }>): string {
  const when = (d: Date) => d.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  return files.map(f => `  📄 ${f.path} (${f.size < 1024 ? `${f.size}B` : `${(f.size / 1024).toFixed(1)}KB`}, changed ${when(f.modified)})`).join('\n');
}

// Names every project is expected to have its own of; a copy elsewhere is not a duplicate.
const PER_PROJECT_NAMES = new Set(['readme.md', 'index.html', 'style.css', 'script.js', 'main.py', '__init__.py', 'package.json', 'requirements.txt']);

function stripMisplacedSharedPrefix(filePath: string): string {
  if (!filePath) return filePath;
  const parts = filePath.split('/').filter(Boolean);
  if (parts.length < 2) return filePath;
  // Pattern: selfies_X/<shared_dir>/...  →  <shared_dir>/...
  if (parts[0].startsWith('selfies_') && SHARED_TOP_LEVEL_DIRS.has(parts[1])) {
    const corrected = parts.slice(1).join('/');
    console.warn(`   🔀 Path corrected: "${filePath}" → "${corrected}" (${parts[1]} is top-level, not inside selfies_*)`);
    return corrected;
  }
  return filePath;
}

export default class WorkspaceFilesHandler extends BaseSkillHandler {
  canHandle(toolName: string): boolean {
    return TOOL_NAMES.has(toolName);
  }

  async execute(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    switch (toolCall.name) {
      case 'workspace_write_file':
        return this.writeFile(toolCall, ctx);
      case 'workspace_read_file':
        return this.readFile(toolCall, ctx);
      case 'workspace_list_files':
        return this.listFiles(toolCall);
      case 'workspace_create_folder':
        return this.createFolder(toolCall, ctx);
      case 'workspace_create_project':
        return this.createProject(toolCall, ctx);
      case 'workspace_delete_file':
        return this.deleteFile(toolCall);
      case 'workspace_rename_project':
        return this.renameProject(toolCall);
      case 'workspace_restore_file':
        return this.restoreFile(toolCall);
      default:
        return this.error(toolCall, `Unknown workspace tool: ${toolCall.name}`);
    }
  }

  /**
   * Sanitize a file path from LLM output.
   * Weak models sometimes hallucinate characters like %, {, }, etc.
   * Instead of erroring, clean the path so the operation succeeds.
   */
  private sanitizePath(filePath: string): string {
    // Strip characters that are never valid in file paths
    let cleaned = filePath.replace(/[{}%<>|*?"\\;=+~`!@#$^&:]/g, '');
    // Collapse multiple spaces into underscore, trim each path segment
    cleaned = cleaned.replace(/\s{2,}/g, '_');
    cleaned = cleaned.split('/').map(s => s.trim()).filter(Boolean).join('/');
    // Collapse multiple slashes
    cleaned = cleaned.replace(/\/{2,}/g, '/');
    if (cleaned !== filePath) {
      console.warn(`   ⚠️ Path auto-sanitized: "${filePath}" → "${cleaned}"`);
    }
    return cleaned;
  }

  private async writeFile(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    try {
      const { sessionFileCount } = ctx;
      if (sessionFileCount.created >= sessionFileCount.maxAllowed) {
        return this.error(toolCall, `Session file creation limit reached (${sessionFileCount.maxAllowed}). Cannot create more files in this session.`);
      }

      // Accept common aliases for path
      let filePath = (toolCall.arguments.path || toolCall.arguments.file_path || toolCall.arguments.filename) as string;
      // Stringify objects/arrays if model passes non-string content
      const rawContent = toolCall.arguments.content;
      const content = typeof rawContent === 'string' ? rawContent
        : rawContent != null ? JSON.stringify(rawContent, null, 2) : '';

      // Missing-path safety net: some weaker models (observed on Lissa) systematically
      // send `content` without `path`. Instead of returning a hard error that burns
      // an iteration, try to derive a filename from the content and save it under
      // an inbox folder scoped to the current Choom. The model is told exactly
      // where the file went so it can reference it later.
      let inferredPath = false;
      if (!filePath && content) {
        const choomName = ((ctx.choom as Record<string, unknown>)?.name as string) || 'unassigned';
        const choomSlug = choomName.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'unassigned';
        // Try to extract a filename from the first markdown heading or first non-empty line
        const titleMatch = content.match(/^\s*#+\s*(.+?)$/m);
        const firstLine = content.split('\n').map(l => l.trim()).find(l => l.length > 0) || '';
        const rawTitle = (titleMatch?.[1] || firstLine || 'untitled').slice(0, 60);
        const slug = rawTitle.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'note';
        const today = new Date().toISOString().slice(0, 10); // YYYY-MM-DD
        // Detect file extension hint from content (fenced block lang or raw code patterns)
        const fenceMatch = content.match(/^```(\w+)/m);
        const fenceLang = fenceMatch?.[1]?.toLowerCase() || '';
        const langToExt: Record<string, string> = {
          python: '.py', py: '.py', javascript: '.js', js: '.js', typescript: '.ts', ts: '.ts',
          bash: '.sh', sh: '.sh', shell: '.sh', json: '.json', yaml: '.yaml', yml: '.yaml',
          html: '.html', css: '.css', sql: '.sql', markdown: '.md', md: '.md',
        };
        const ext = langToExt[fenceLang] || '.md';
        filePath = `${choomSlug}_inbox/${today}_${slug}${ext}`;
        inferredPath = true;
        console.warn(`   ⚠️  workspace_write_file called without path — inferred "${filePath}" from content for ${choomName}`);
      }

      if (!filePath) {
        return this.error(toolCall, 'path is required. Provide a relative file path like "my_project/file.md". You must include BOTH "path" and "content" parameters — do not send only content.');
      }

      // Auto-sanitize garbled paths from weak models (e.g., "home %_assistant/good_m}orning.yaml")
      const sanitizedPath = stripMisplacedSharedPrefix(this.sanitizePath(filePath));

      const ws = new WorkspaceService(WORKSPACE_ROOT, WORKSPACE_MAX_FILE_SIZE_KB, WORKSPACE_ALLOWED_EXTENSIONS);
      // append: add to the end of the file. A long file sent in one call can
      // arrive empty from a local model (Eve, 2026-10-25: four 2½-minute writes
      // lost), so writing it in parts has to be possible. No file yet: starts it.
      const append = toolCall.arguments.append === true || toolCall.arguments.append === 'true';
      let appendedTo: number | null = null;
      let toWrite = content;
      if (append) {
        try {
          const existing = await ws.readFile(sanitizedPath);
          appendedTo = existing.length;
          toWrite = existing + (existing && !existing.endsWith('\n') && content ? '\n' : '') + content;
        } catch { /* no file yet */ }
      }
      // Her page and her board stay short (lib/own-page.ts): refuse, and say why, rather than cut.
      const limit = ownFileLimit(sanitizedPath);
      if (limit && toWrite.trim().length > limit.max) {
        return this.error(toolCall, overLimitMessage(limit.what, toWrite.trim().length, limit.max, appendedTo !== null));
      }
      // A new file whose name already exists elsewhere is often a second copy
      // of a shared file: where a file lands follows the room or project she
      // is in, and REED_RULES.md had two copies that drifted apart within an
      // evening (2026-10-29). It is saved either way; the result says where
      // the others are. Looked up before the write, so this one isn't listed.
      const baseName = sanitizedPath.split('/').pop() || '';
      const sameNameElsewhere = appendedTo === null && !PER_PROJECT_NAMES.has(baseName.toLowerCase())
        && !fs.existsSync(path.join(WORKSPACE_ROOT, sanitizedPath))
        ? findWorkspaceFilesNamed(WORKSPACE_ROOT, baseName)
        : [];
      // Empty content over a file that has text is never meant: a long write from a local model
      // can arrive empty (see append above), and on 2026-11-25 one did, replacing Eve's whole
      // growth journal (ten weeks of entries) with nothing. Refuse it and leave the file alone.
      if (appendedTo === null && !content.trim()) {
        let there = 0;
        try { there = (await ws.readFile(sanitizedPath)).trim().length; } catch { /* a new file */ }
        if (there > 0) {
          console.warn(`   🛑 Workspace write refused: empty content over ${sanitizedPath} (${there} chars kept)`);
          return this.error(toolCall, `Nothing was written: the content arrived EMPTY, and "${sanitizedPath}" already holds ${there} characters, which are untouched. If you meant to add to the file, send the text again with append=true (a long text in parts, a few hundred lines per call). To really empty a file, delete it with workspace_delete_file.`);
        }
      }
      // Replacing a file keeps the old one (WorkspaceService.keepVersion); say so, and say it
      // loudly when the new text is much shorter, which is what a missed append=true looks like.
      let replacedNote = '';
      if (appendedTo === null) {
        try {
          const before = await ws.readFile(sanitizedPath);
          if (before && before !== toWrite && !toWrite.startsWith(before)) {
            const muchShorter = before.length > 400 && toWrite.length < before.length * 0.6;
            replacedNote = muchShorter
              ? ` WARNING: this REPLACED a longer file (${before.length} chars before, ${toWrite.length} now). If you meant to ADD to it, call workspace_restore_file(path="${sanitizedPath}") to get the earlier text back, then write your addition with append=true.`
              : ` (This replaced the ${before.length}-char file that was there; the earlier version is kept, and workspace_restore_file(path="${sanitizedPath}") brings it back.)`;
          }
        } catch { /* a new file */ }
      }
      const result = await ws.writeFile(sanitizedPath, toWrite);

      if (appendedTo === null) sessionFileCount.created++;

      ctx.send({ type: 'file_created', path: sanitizedPath });

      const pathNote = sanitizedPath !== filePath ? ` (path corrected from "${filePath}" to "${sanitizedPath}")` : '';
      const inferredNote = inferredPath
        ? ` [Note: no path was provided in the tool call — a filename was inferred from the content and the file was saved to "${sanitizedPath}". Next time, include a "path" parameter explicitly.]`
        : '';
      const appendNote = appendedTo !== null ? ` (appended ${content.length} chars after the existing ${appendedTo})` : '';
      const sameNameNote = sameNameElsewhere.length > 0
        ? `Saved as a new file. ${sameNameElsewhere.length === 1 ? 'Another file with this name already exists' : 'Other files with this name already exist, newest first'}:\n${describeNamedFiles(sameNameElsewhere)}\nIf you meant to add to ${sameNameElsewhere.length === 1 ? 'that one' : 'one of those'}, update it instead (append=true adds to the end). If this is a separate file on purpose, carry on.`
        : '';
      console.log(`   📝 Workspace write: ${sanitizedPath}${pathNote}${inferredPath ? ' (inferred)' : ''}${appendNote}${sameNameNote ? ` (same name also at ${sameNameElsewhere.map(f => f.path).join(', ')})` : ''}`);
      return this.success(toolCall, { success: true, message: result + appendNote + pathNote + inferredNote + replacedNote, path: sanitizedPath, ...(appendedTo !== null && { appended: true }), ...(sameNameNote && { note: sameNameNote }) });
    } catch (err) {
      console.error('   ❌ Workspace write error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Failed to write file: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async readFile(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    const filePath = stripMisplacedSharedPrefix(this.sanitizePath((toolCall.arguments.path || toolCall.arguments.file_path || toolCall.arguments.filename) as string || ''));
    const ws = new WorkspaceService(WORKSPACE_ROOT, WORKSPACE_MAX_FILE_SIZE_KB, WORKSPACE_ALLOWED_EXTENSIONS);

    // Intercept image/binary files — reading raw bytes as text is useless.
    // Redirect to analyze_image which handles vision properly.
    const IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'tiff', 'tif', 'svg', 'ico']);
    const BINARY_EXTS = new Set(['pdf', 'zip', 'tar', 'gz', 'rar', '7z', 'exe', 'bin', 'dll', 'so', 'dylib', 'mp3', 'mp4', 'wav', 'avi', 'mov', 'mkv', 'flac', 'ogg', 'wma', 'psd', 'ai', 'sketch']);
    const fileExt = filePath.split('.').pop()?.toLowerCase() || '';
    if (IMAGE_EXTS.has(fileExt)) {
      // Reading a picture means wanting to know what's in it: look at it now,
      // in this call (2026-10-29). The redirect used to be an error, which cost
      // her a round to call analyze_image and counted as a tool failure (Eve,
      // tower_cam/evening_tower_oct28_2100.jpg). Same code as analyze_image.
      console.log(`   🖼️  Workspace read of an image: ${filePath} — looking at it with analyze_image`);
      const look = await new ImageAnalysisHandler().execute(
        { id: `${toolCall.id}-look`, name: 'analyze_image', arguments: { image_path: filePath, prompt: 'Describe this image in detail: what it shows, any text in it, and anything notable.' } },
        ctx,
      );
      const seen = look.result as { analysis?: string; model?: string } | null;
      if (!look.error && seen?.analysis) {
        return this.success(toolCall, {
          success: true,
          path: filePath,
          kind: 'image',
          description: seen.analysis,
          message: `"${filePath}" is an image, so here is what the vision model sees in it (not the file's bytes). For a closer look at one detail, call analyze_image(image_path="${filePath}", prompt="<your question>").`,
        });
      }
      // The look itself failed (no such file, vision down): its error says why.
      return this.error(toolCall, look.error || `"${filePath}" is an image file; the vision model gave no description. Try analyze_image(image_path="${filePath}").`);
    }
    if (BINARY_EXTS.has(fileExt)) {
      console.log(`   ⚠️  Workspace read blocked: ${filePath} is a binary file`);
      return this.error(toolCall, `"${filePath}" is a binary file (.${fileExt}) and cannot be read as text.`);
    }

    try {
      let content = await ws.readFile(filePath);

      // Truncate large reads to prevent context bloat that causes LLM timeouts.
      // Data files get a tighter limit since models rarely need full content.
      const ext = filePath.split('.').pop()?.toLowerCase() || '';
      const dataExts = new Set(['json', 'csv', 'tsv', 'xml', 'log']);
      const maxChars = dataExts.has(ext) ? 12000 : 30000;
      let truncated = false;
      if (content.length > maxChars) {
        const originalLen = content.length;
        content = content.slice(0, maxChars);
        truncated = true;
        content += `\n\n[... truncated — showing first ${maxChars.toLocaleString()} of ${originalLen.toLocaleString()} chars. File is too large to include fully in context.]`;
      }

      console.log(`   📖 Workspace read: ${filePath}${truncated ? ` (truncated to ${maxChars} chars)` : ''}`);
      return this.success(toolCall, { success: true, content });
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : String(err);
      const isNotFound = /ENOENT|no such file or directory/i.test(errMsg);
      const isDirectory = /EISDIR|illegal operation on a directory/i.test(errMsg);

      // Directory-instead-of-file recovery: Eve (and others) sometimes pass
      // a directory path to workspace_read_file. Instead of a confusing EISDIR,
      // auto-list the directory so the model can see its contents and pick
      // the actual file it wanted.
      if (isDirectory && filePath) {
        try {
          const entries = await ws.listFiles(filePath);
          const formatted = entries.slice(0, 40).map(e => {
            if (e.type === 'directory') return `  \uD83D\uDCC1 ${e.name}/`;
            const sizeStr = e.size < 1024 ? `${e.size}B` : `${(e.size / 1024).toFixed(1)}KB`;
            return `  \uD83D\uDCC4 ${e.name} (${sizeStr})`;
          }).join('\n') || '  (empty directory)';
          const more = entries.length > 40 ? `\n  ... and ${entries.length - 40} more entries` : '';
          console.log(`   📁 ${filePath} is a directory — auto-listed instead of reading`);
          return this.error(
            toolCall,
            `"${filePath}" is a directory, not a file. Here's what's inside:\n${formatted}${more}\n\nCall workspace_read_file with one of these specific file paths (e.g., "${filePath}/${entries.find(e => e.type === 'file')?.name || 'filename'}").`
          );
        } catch { /* fall through to generic error */ }
      }

      // Dead-path loop breaker: when a file doesn't exist, auto-list the closest
      // existing ancestor directory and return that listing as part of the error.
      // This prevents models (like Genesis hallucinating files under curiosity_cabinet/)
      // from wasting iterations retrying fantasy paths — they get actual filenames
      // to choose from instead of a bare ENOENT.
      if (isNotFound && filePath) {
        // The same file name elsewhere in the workspace is almost always the
        // file she meant; say where, before any directory listing.
        const baseName = filePath.split('/').pop() || '';
        const sameName = baseName.includes('.') ? findWorkspaceFilesNamed(WORKSPACE_ROOT, baseName) : [];
        if (sameName.length > 0) {
          console.log(`   📁 ${filePath} not found — same name at ${sameName.map(f => f.path).join(', ')}`);
          return this.error(
            toolCall,
            `File not found: "${filePath}". ${sameName.length === 1 ? 'A file with that name is at' : 'Files with that name, newest first'}:\n${describeNamedFiles(sameName)}\n\nRead the one you meant with workspace_read_file and that exact path. If none of these is it, call workspace_list_files.`
          );
        }

        const ancestors: string[] = [];
        const segments = filePath.split('/').filter(Boolean);
        // Walk up: parent, grandparent, ..., workspace root
        for (let i = segments.length - 1; i >= 0; i--) {
          ancestors.push(segments.slice(0, i).join('/'));
        }

        for (const dir of ancestors) {
          try {
            const entries = await ws.listFiles(dir);
            if (entries.length > 0) {
              const formatted = entries.slice(0, 40).map(e => {
                if (e.type === 'directory') return `  \uD83D\uDCC1 ${e.name}/`;
                const sizeStr = e.size < 1024 ? `${e.size}B` : `${(e.size / 1024).toFixed(1)}KB`;
                return `  \uD83D\uDCC4 ${e.name} (${sizeStr})`;
              }).join('\n');
              const more = entries.length > 40 ? `\n  ... and ${entries.length - 40} more entries` : '';
              const dirLabel = dir || '(workspace root)';
              console.log(`   📁 ${filePath} not found — auto-listed ${dirLabel} (${entries.length} entries)`);
              return this.error(
                toolCall,
                `File not found: "${filePath}". The closest existing directory is "${dirLabel}" — here's what's actually in it:\n${formatted}${more}\n\nUse one of these exact paths or call workspace_list_files on a different directory. Do NOT retry the same filename.`
              );
            }
          } catch { /* try next ancestor */ }
        }
      }

      console.error('   ❌ Workspace read error:', errMsg);
      return this.error(toolCall, `Failed to read file: ${errMsg}`);
    }
  }

  private async listFiles(toolCall: ToolCall): Promise<ToolResult> {
    try {
      const dirPath = stripMisplacedSharedPrefix(this.sanitizePath((toolCall.arguments.path as string) || ''));

      const ws = new WorkspaceService(WORKSPACE_ROOT, WORKSPACE_MAX_FILE_SIZE_KB, WORKSPACE_ALLOWED_EXTENSIONS);
      // A folder that does not exist used to list as "(empty directory)" — the
      // scheduler prompt points at choom_commons/for_<name>/ and DeepSeek spent
      // five iterations probing the same missing folder at different depths
      // (2026-09-12). Say it is missing so she can move on or create it.
      if (dirPath && !(await ws.directoryExists(dirPath))) {
        return this.error(toolCall, `Folder "${dirPath}" does not exist in the workspace. Call workspace_list_files with no path to see what is there, or workspace_create_folder to create it.`);
      }
      // Recursive so files nested in subfolders are visible (prevents the
      // "didn't see my journal in journals/, made a new one" duplication). Paths
      // are root-relative and directly usable in read/write tools.
      // Depth 2 / 80 entries by default (Phase 1, 2026-09-12): depth 4 / 300
      // returned 51k chars for a folder of selfies on a grounding turn. Folders
      // at the cut-off show how many items are inside; `depth` opens deeper.
      // The ROOT lists one level: it is the map of projects, and at depth 2 a
      // big selfie album filled the 80-entry cap before other projects showed
      // ("that listing got truncated by Aloy's big album" — DeepSeek, 2026-09-12).
      // Inside a project, depth 2 so a nested journal is visible.
      const depthArg = Number(toolCall.arguments.depth);
      const maxDepth = Number.isFinite(depthArg) && depthArg > 0 ? Math.min(4, Math.floor(depthArg)) : (dirPath ? 2 : 1);
      const maxEntries = maxDepth >= 3 ? 300 : 80;
      const { entries, truncated, newest } = await ws.listFilesRecursive(dirPath, maxDepth, maxEntries);

      // "What did I make lately" in one call: the newest files in the listed
      // tree, named up front with a relative age. This is what a wake-up needs
      // to find yesterday's image without opening folders one by one.
      const age = (ms: number) => {
        const m = Math.max(0, Math.round((Date.now() - ms) / 60000));
        if (m < 60) return `${m}m ago`;
        const h = Math.round(m / 60);
        if (h < 48) return `${h}h ago`;
        return `${Math.round(h / 24)}d ago`;
      };
      const newestLine = newest.length > 0
        ? `Newest files: ${newest.map(n => `${n.path} (${age(n.mtimeMs)})`).join(', ')}\n\n`
        : '';

      const formatted = entries.length === 0
        ? '(empty directory)'
        : newestLine + entries.map(e => {
            if (e.type === 'directory') {
              const inside = typeof e.children === 'number' && e.children > 0 ? ` (${e.children} inside)` : '';
              return `\uD83D\uDCC1 ${e.path}/${inside}`;
            }
            const sizeStr = e.size < 1024
              ? `${e.size}B`
              : `${(e.size / 1024).toFixed(1)}KB`;
            return `\uD83D\uDCC4 ${e.path} (${sizeStr})`;
          }).join('\n') + (truncated ? '\n\u2026 (more entries not shown \u2014 list a subfolder, or pass depth, to see the rest)' : '');

      console.log(`   📂 Workspace list (depth ${maxDepth}): ${dirPath || '/'} (${entries.length} entries${truncated ? ', truncated' : ''})`);
      // `formatted` is the copy the model reads; the structured entries were a
      // second, larger copy of the same information.
      return this.success(toolCall, { success: true, entry_count: entries.length, truncated, formatted });
    } catch (err) {
      console.error('   ❌ Workspace list error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Failed to list files: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async createFolder(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    try {
      const { sessionFileCount } = ctx;
      if (sessionFileCount.created >= sessionFileCount.maxAllowed) {
        return this.error(toolCall, `Session file creation limit reached (${sessionFileCount.maxAllowed}). Cannot create more folders in this session.`);
      }

      // Accept common aliases: path, folder, name, project_name, folder_name
      const rawPath = (toolCall.arguments.path || toolCall.arguments.folder || toolCall.arguments.name || toolCall.arguments.project_name || toolCall.arguments.folder_name) as string;
      if (!rawPath) {
        return this.error(toolCall, 'path is required. Provide a relative folder path (e.g., "my_project")');
      }
      const folderPath = this.sanitizePath(rawPath);

      const ws = new WorkspaceService(WORKSPACE_ROOT, WORKSPACE_MAX_FILE_SIZE_KB, WORKSPACE_ALLOWED_EXTENSIONS);
      const result = await ws.createFolder(folderPath);

      sessionFileCount.created++;

      ctx.send({ type: 'file_created', path: folderPath });

      console.log(`   📁 Workspace create folder: ${folderPath}`);
      return this.success(toolCall, { success: true, message: result });
    } catch (err) {
      console.error('   ❌ Workspace create folder error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Failed to create folder: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async createProject(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    try {
      const { sessionFileCount } = ctx;
      if (sessionFileCount.created >= sessionFileCount.maxAllowed) {
        return this.error(toolCall, `Session file creation limit reached.`);
      }

      const rawName = (toolCall.arguments.name || toolCall.arguments.project_name) as string;
      const description = (toolCall.arguments.description || '') as string;
      const assignedChoom = (toolCall.arguments.assigned_choom || (ctx.choom as Record<string, unknown>).name || '') as string;

      if (!rawName) {
        return this.error(toolCall, 'name is required. Provide a snake_case project name (e.g., "my_project")');
      }
      const name = this.sanitizePath(rawName);

      const projectService = new ProjectService(WORKSPACE_ROOT);
      const project = await projectService.createProject(name, {
        description,
        assignedChoom: assignedChoom,
        status: 'active',
      });

      sessionFileCount.created++;

      ctx.send({ type: 'file_created', path: `${project.folder}/.choom-project.json` });

      console.log(`   📂 Project created: ${project.folder} (assigned to ${assignedChoom || 'unassigned'})`);

      // Donny asked for it ("create a project called X", "we're working in project X"):
      // the chat works in it from now on, and his header shows it. A project she
      // starts on her own doesn't move the chat; he picks the project.
      let pinned = false;
      if (ctx.ownerTurn && ctx.chatId && (asksForNewProject(ctx.message) || chosenProject(ctx.message, [project]))) {
        pinned = await pinChatProject(ctx.chatId, project.folder).then(() => true, (e) => {
          console.warn(`   ⚠️ Could not pin project "${project.folder}" to the chat:`, e instanceof Error ? e.message : e);
          return false;
        });
        if (pinned) {
          ctx.send({ type: 'project_set', chatId: ctx.chatId, folder: project.folder, name: project.metadata.name || project.folder });
          ctx.onProjectPinned?.(project.folder);
          console.log(`   📌 ${(ctx.choom as Record<string, unknown>).name} — pinned project "${project.folder}" to this chat (Donny asked for it)`);
        }
      }

      return this.success(toolCall, {
        success: true,
        project_folder: project.folder,
        metadata: project.metadata,
        message: `Project "${name}" created at ${project.folder}/. All project files should use paths starting with "${project.folder}/".`
          + (pinned ? ` This chat now works in ${project.folder}/ (Donny's "Working in" shows it).` : ''),
      });
    } catch (err) {
      console.error('   ❌ Project create error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Failed to create project: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async deleteFile(toolCall: ToolCall): Promise<ToolResult> {
    try {
      const filePath = this.sanitizePath((toolCall.arguments.path as string) || '');

      const ws = new WorkspaceService(WORKSPACE_ROOT, WORKSPACE_MAX_FILE_SIZE_KB, WORKSPACE_ALLOWED_EXTENSIONS);
      await ws.deleteFile(filePath);

      console.log(`   🗑️ Workspace delete: ${filePath}`);
      return this.success(toolCall, { success: true, message: `Deleted: ${filePath}. If that was a mistake, workspace_restore_file(path="${filePath}") brings it back.` });
    } catch (err) {
      console.error('   ❌ Workspace delete error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Failed to delete file: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  // Bring back an earlier version of a file, or a deleted file (2026-12-14). With list=true, or a
  // folder as the path, it only shows what is kept.
  private async restoreFile(toolCall: ToolCall): Promise<ToolResult> {
    try {
      const a = toolCall.arguments || {};
      const filePath = stripMisplacedSharedPrefix(this.sanitizePath(String(a.path || a.file_path || a.filename || '')));
      const version = typeof a.version === 'string' && a.version.trim() ? a.version.trim() : undefined;
      const listOnly = a.list === true || /^(true|yes|1)$/i.test(String(a.list ?? ''));
      const ws = new WorkspaceService(WORKSPACE_ROOT, WORKSPACE_MAX_FILE_SIZE_KB, WORKSPACE_ALLOWED_EXTENSIONS);
      const when = (d: Date) => d.toLocaleString('en-US', { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/Denver' });

      const versions = filePath ? await ws.listVersions(filePath) : [];
      if (!versions.length) {
        // A folder (or nothing kept under that name): show which files near it can be restored.
        const near = await ws.listFilesWithHistory(filePath && !/\.[a-z0-9]{1,6}$/i.test(filePath) ? filePath : path.dirname(filePath || '.') === '.' ? '' : path.dirname(filePath));
        return this.success(toolCall, {
          success: true,
          restored: false,
          files_with_versions: near.map(f => `${f.path} | ${f.versions} version${f.versions === 1 ? '' : 's'}, newest kept ${when(f.newest)}${f.exists ? '' : ' | DELETED (restore brings it back)'}`),
          message: near.length
            ? `${filePath && /\.[a-z0-9]{1,6}$/i.test(filePath) ? `No earlier version of "${filePath}" is kept. ` : ''}These files ${filePath ? 'in that folder ' : ''}have earlier versions; call workspace_restore_file with one of these paths.`
            : `No earlier versions are kept ${filePath ? `for "${filePath}" or anything beside it` : 'anywhere yet'}. Versions are kept from 2026-12-14 on, each time a file is replaced or deleted.`,
        });
      }
      const lines = versions.map(v => `${v.version} | kept ${when(v.savedAt)} | ${v.size} bytes | ${v.why === 'deleted' ? 'the file as it was when deleted' : v.why === 'restored-over' ? 'what a restore replaced' : 'the file before a write replaced it'}`);
      if (listOnly) {
        return this.success(toolCall, { success: true, restored: false, path: filePath, versions: lines, message: `${versions.length} earlier version${versions.length === 1 ? '' : 's'} of "${filePath}", newest first. Call again without list (newest that differs from the file now) or with version="<stamp>".` });
      }
      const r = await ws.restoreFile(filePath, version);
      console.log(`   ♻️  Workspace restore: ${filePath} ← ${r.version} (${r.size} bytes${r.replacedSize !== null ? `, replacing ${r.replacedSize}` : ', file was gone'})`);
      return this.success(toolCall, {
        success: true,
        restored: true,
        path: filePath,
        version: r.version,
        size: r.size,
        message: `Restored "${filePath}" to its version from ${r.version} (${r.size} bytes).${r.replacedSize !== null ? ` What was there (${r.replacedSize} bytes) is kept as a version too, so this can be undone the same way.` : ' The file had been deleted and is back.'} Read it to check it is the one you wanted${versions.length > 1 ? `; ${versions.length - 1} other version${versions.length === 2 ? '' : 's'} can be listed with list=true` : ''}.`,
      });
    } catch (err) {
      console.error('   ❌ Workspace restore error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Failed to restore file: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async renameProject(toolCall: ToolCall): Promise<ToolResult> {
    try {
      const oldName = toolCall.arguments.old_name as string;
      const newName = toolCall.arguments.new_name as string;

      const projectService = new ProjectService(WORKSPACE_ROOT);
      const result = await projectService.renameProject(oldName, newName);

      console.log(`   🔄 Workspace rename: "${oldName}" → "${result.folder}"`);
      return this.success(toolCall, {
        success: true,
        message: `Renamed project "${oldName}" to "${result.folder}"`,
        project: result,
      });
    } catch (err) {
      console.error('   ❌ Workspace rename error:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Failed to rename project: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }
}
