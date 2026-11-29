import { BaseSkillHandler, SkillHandlerContext } from '@/lib/skill-handler';
import type { ToolCall, ToolResult } from '@/lib/types';
import { WORKSPACE_ROOT } from '@/lib/config';
import { translateLegacyPaths, legacyPathNote } from '@/lib/legacy-paths';
import * as fs from 'fs';
import * as path from 'path';
import { choomHasSshPermission, REMOTE_SSH_DISABLED_MESSAGE } from '@/lib/choom-permissions';
import { SshExecutor } from '@/lib/ssh-executor';
import { secretAccessRefusal, scrubKnownSecrets } from '@/lib/secret-guard';
import {
  cleanJobCommand, ensureJobWatcher, listJobs, startJob, stopJob, type JobOrigin,
} from '@/lib/background-jobs';

// Jobs that ended while the app was down still wake their Choom: the watcher starts with the skills.
ensureJobWatcher();

/** Home Assistant's address from Settings > Smart Home, for the key guard. */
function haBaseUrl(ctx: SkillHandlerContext): string | undefined {
  const ha = (ctx.settings as Record<string, unknown> | undefined)?.homeAssistant as { baseUrl?: string } | undefined;
  return ha?.baseUrl || undefined;
}

/**
 * Try to infer project_folder from code content by checking which workspace
 * project contains files referenced in the code (e.g., "train.py", "run.log").
 */
function inferProjectFolder(code: string): string | null {
  // Extract filenames referenced in the code (open("file.py"), "file.log", etc.)
  const fileRefs = new Set<string>();
  const patterns = [
    /open\(["']([^"'/]+\.\w+)["']/g,          // open("train.py")
    /["']([^"'/]+\.(?:py|log|tsv|csv|json|txt|yaml|toml))["']/g,  // "train.py", "run.log"
  ];
  for (const pattern of patterns) {
    let match;
    while ((match = pattern.exec(code)) !== null) {
      fileRefs.add(match[1]);
    }
  }
  if (fileRefs.size === 0) return null;

  // Scan workspace directories for matches
  try {
    const entries = fs.readdirSync(WORKSPACE_ROOT, { withFileTypes: true });
    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      const projectDir = path.join(WORKSPACE_ROOT, entry.name);
      for (const ref of fileRefs) {
        if (fs.existsSync(path.join(projectDir, ref))) {
          console.log(`   🔍 Inferred project_folder="${entry.name}" from file reference "${ref}" in code`);
          return entry.name;
        }
      }
    }
  } catch { /* ignore */ }
  return null;
}

const CODE_TOOLS = new Set([
  'execute_code',
  'create_venv',
  'install_package',
  'run_command',
  'start_background_job',
  'check_background_jobs',
  'stop_background_job',
  'run_ssh_command',
  'ssh_copy_file',
]);

/** Delegation, autonomous and briefing threads: nobody reads a note left there. */
const NOT_HIS_CONVERSATION = /^(\[Delegation\]|\[Autonomous\]|Briefing |\[group scratch\])/;

/**
 * Who a background job wakes when it ends: the chat she started it in when that is her
 * conversation with Donny; otherwise (a heartbeat, a room, a delegation) a wake-up of her own,
 * told which room. Nobody for the skill test page, which has no real Choom.
 */
async function jobOrigin(ctx: SkillHandlerContext): Promise<JobOrigin> {
  const { default: prisma } = await import('@/lib/db');
  const choom = await prisma.choom.findUnique({ where: { id: ctx.choomId }, select: { id: true } }).catch(() => null);
  if (!choom) return { kind: 'none' };
  if (ctx.isGroupTurn || ctx.groupRoomId) {
    const room = ctx.groupRoomId
      ? await prisma.groupRoom.findUnique({ where: { id: ctx.groupRoomId }, select: { title: true } }).catch(() => null)
      : null;
    return { kind: 'wake', ...(ctx.groupRoomId ? { room_id: ctx.groupRoomId, room_title: room?.title || undefined } : {}) };
  }
  if (ctx.isHeartbeat) return { kind: 'wake' };
  const chat = await prisma.chat.findUnique({ where: { id: ctx.chatId }, select: { title: true, archived: true } }).catch(() => null);
  if (!chat || chat.archived || NOT_HIS_CONVERSATION.test(chat.title || '')) return { kind: 'wake' };
  return { kind: 'chat', chat_id: ctx.chatId };
}

export default class CodeExecutionHandler extends BaseSkillHandler {
  canHandle(toolName: string): boolean {
    return CODE_TOOLS.has(toolName);
  }

  async execute(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    switch (toolCall.name) {
      case 'execute_code':
        return this.executeCode(toolCall, ctx);
      case 'create_venv':
        return this.createVenv(toolCall);
      case 'install_package':
        return this.installPackage(toolCall);
      case 'run_command':
        return this.runCommand(toolCall, ctx);
      case 'start_background_job':
        return this.startBackgroundJob(toolCall, ctx);
      case 'check_background_jobs':
        return this.checkBackgroundJobs(toolCall, ctx);
      case 'stop_background_job':
        return this.stopBackgroundJob(toolCall, ctx);
      case 'run_ssh_command':
        return this.runSshCommand(toolCall, ctx);
      case 'ssh_copy_file':
        return this.runSshCopyFile(toolCall, ctx);
      default:
        return this.error(toolCall, `Unknown code execution tool: ${toolCall.name}`);
    }
  }

  private async executeCode(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    try {
      const { CodeSandbox } = await import('@/lib/code-sandbox');
      const sandbox = new CodeSandbox(WORKSPACE_ROOT);
      // The NUC's old projects folder in her code means this one (lib/legacy-paths.ts).
      const { text: code, changed: movedPath } = translateLegacyPaths((toolCall.arguments.code || toolCall.arguments.command) as string);
      const refusal = secretAccessRefusal(code, haBaseUrl(ctx));
      if (refusal) {
        console.log(`   🔑 execute_code refused: ${refusal.slice(0, 90)}`);
        return this.error(toolCall, refusal);
      }
      const projectFolder = (toolCall.arguments.project_folder || toolCall.arguments.projectFolder || toolCall.arguments.folder || (code && inferProjectFolder(code))) as string;
      const language = (toolCall.arguments.language || 'python') as 'python' | 'node';
      const timeoutSeconds = toolCall.arguments.timeout_seconds as number | undefined;
      const timeoutMs = timeoutSeconds ? Math.min(timeoutSeconds * 1000, 600_000) : undefined;

      const result = language === 'python'
        ? await sandbox.executePython(projectFolder, code, timeoutMs)
        : await sandbox.executeNode(projectFolder, code, timeoutMs);
      return this.success(toolCall, scrubKnownSecrets(movedPath ? { ...result, note: legacyPathNote() } : result));
    } catch (err) {
      console.error('   Code execution failed:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Code execution failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async createVenv(toolCall: ToolCall): Promise<ToolResult> {
    try {
      const { CodeSandbox } = await import('@/lib/code-sandbox');
      const sandbox = new CodeSandbox(WORKSPACE_ROOT);
      const projectFolder = toolCall.arguments.project_folder as string;
      const runtime = toolCall.arguments.runtime as 'python' | 'node';

      const result = runtime === 'python'
        ? await sandbox.createPythonVenv(projectFolder)
        : await sandbox.initNodeProject(projectFolder);
      return this.success(toolCall, result);
    } catch (err) {
      console.error('   Environment creation failed:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Environment creation failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async installPackage(toolCall: ToolCall): Promise<ToolResult> {
    try {
      const { CodeSandbox } = await import('@/lib/code-sandbox');
      const sandbox = new CodeSandbox(WORKSPACE_ROOT);
      const projectFolder = toolCall.arguments.project_folder as string;
      const runtime = toolCall.arguments.runtime as 'python' | 'node';
      const packages = toolCall.arguments.packages as string[];

      const result = runtime === 'python'
        ? await sandbox.pipInstall(projectFolder, packages)
        : await sandbox.npmInstall(projectFolder, packages);
      return this.success(toolCall, result);
    } catch (err) {
      console.error('   Package install failed:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Package install failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  /**
   * The folder and command of a run_command or start_background_job call: the old NUC path
   * translated, the key guard applied, and the folder taken from a "cd <folder> &&" prefix, an
   * absolute workspace path or a file it names when she left project_folder out.
   */
  private shellArgs(toolCall: ToolCall, ctx: SkillHandlerContext):
    { refusal: string } | { refusal?: undefined; projectFolder: string; command: string; movedPath: boolean } {
    let projectFolder = toolCall.arguments.project_folder as string;
    // The NUC's old projects folder in her command means this one (lib/legacy-paths.ts).
    const translated = translateLegacyPaths(toolCall.arguments.command as string);
    let command = translated.text;
    // Checked before the "cd <folder> &&" below is split off, with the folder she gave.
    const refusal = secretAccessRefusal(`${projectFolder || ''} ${command || ''}`, haBaseUrl(ctx));
    if (refusal) {
      console.log(`   🔑 ${toolCall.name} refused: ${refusal.slice(0, 90)}`);
      return { refusal };
    }

    // LLMs often put "cd <folder> && ..." in the command instead of using project_folder.
    // Extract the folder and strip the cd prefix so the sandbox runs in the right directory.
    if (!projectFolder && command) {
      const cdMatch = command.match(/^cd\s+([^\s;&]+)\s*&&\s*(.*)/s);
      if (cdMatch) {
        projectFolder = cdMatch[1];
        command = cdMatch[2];
        console.log(`   🔄 Extracted project_folder="${projectFolder}" from cd prefix in command`);
      }
    }
    // Try to extract project folder from absolute workspace paths in the command
    // e.g., "/home/nuc1/choom-projects/autoresearch-GLM5/file.py" → "autoresearch-GLM5"
    if (!projectFolder && command) {
      const wsEscaped = WORKSPACE_ROOT.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const absMatch = command.match(new RegExp(wsEscaped + '/([^/\\s]+)'));
      if (absMatch) {
        projectFolder = absMatch[1];
        console.log(`   🔄 Extracted project_folder="${projectFolder}" from absolute path in command`);
      }
    }
    // Last resort: infer from file references in the command
    if (!projectFolder && command) {
      projectFolder = inferProjectFolder(command) || projectFolder;
    }
    return { projectFolder, command, movedPath: translated.changed };
  }

  private async runCommand(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    try {
      const { CodeSandbox } = await import('@/lib/code-sandbox');
      const sandbox = new CodeSandbox(WORKSPACE_ROOT);
      const args = this.shellArgs(toolCall, ctx);
      if (args.refusal !== undefined) return this.error(toolCall, args.refusal);
      const { projectFolder, command } = args;
      const timeoutSeconds = toolCall.arguments.timeout_seconds as number | undefined;
      const timeoutMs = timeoutSeconds ? Math.min(timeoutSeconds * 1000, 600_000) : undefined;

      const result = await sandbox.runCommand(projectFolder, command, timeoutMs);
      return this.success(toolCall, scrubKnownSecrets(args.movedPath ? { ...result, note: legacyPathNote() } : result));
    } catch (err) {
      console.error('   Command execution failed:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Command execution failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async startBackgroundJob(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    try {
      const args = this.shellArgs(toolCall, ctx);
      if (args.refusal !== undefined) return this.error(toolCall, args.refusal);
      if (!args.command?.trim()) return this.error(toolCall, 'command is required: the shell command to run in the background.');
      const cleaned = cleanJobCommand(args.command);
      const { CodeSandbox } = await import('@/lib/code-sandbox');
      const { projectDir, shellCommand } = await new CodeSandbox(WORKSPACE_ROOT).prepareCommand(args.projectFolder, cleaned.command);
      const a = toolCall.arguments;
      const started = await startJob({
        choomId: ctx.choomId,
        choomName: String((ctx.choom as { name?: unknown })?.name || 'Choom'),
        projectFolder: args.projectFolder,
        projectDir,
        command: cleaned.command,
        shellCommand,
        label: typeof a.label === 'string' ? a.label : undefined,
        whenDone: typeof a.when_done === 'string' ? a.when_done : undefined,
        maxHours: typeof a.max_hours === 'number' ? a.max_hours : undefined,
        origin: await jobOrigin(ctx),
      });
      if (!started.ok) return this.error(toolCall, started.error);
      console.log(`   ▶️  start_background_job ${started.job.id} (${started.job.state}) in ${args.projectFolder}: "${cleaned.command.slice(0, 80)}"`);
      const notes = [cleaned.note, args.movedPath ? legacyPathNote() : undefined].filter(Boolean);
      return this.success(toolCall, {
        success: true,
        id: started.job.id,
        state: started.job.state,
        log: started.job.log,
        message: started.message,
        ...(started.job.state !== 'running' && started.job.state !== 'starting' ? { log_tail: started.job.log_tail } : {}),
        ...(notes.length ? { note: notes.join(' ') } : {}),
      });
    } catch (err) {
      console.error('   start_background_job failed:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `Could not start the job: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async checkBackgroundJobs(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    const id = typeof toolCall.arguments.id === 'string' ? toolCall.arguments.id.trim() : '';
    const jobs = listJobs(ctx.choomId, id ? { id } : {});
    if (id && jobs.length === 0) {
      const mine = listJobs(ctx.choomId).map(j => `${j.id} "${j.label}" (${j.state})`);
      return this.error(toolCall, `No job ${id} of yours. Your jobs: ${mine.join(', ') || 'none'}.`);
    }
    const running = jobs.filter(j => j.state === 'running' || j.state === 'starting').length;
    return this.success(toolCall, {
      success: true,
      jobs: jobs.map(j => ({
        id: j.id, label: j.label, state: j.state, outcome: j.outcome, started: j.started, ran_for: j.ran_for,
        ...(j.exit_code !== undefined ? { exit_code: j.exit_code } : {}),
        project_folder: j.project_folder, log: j.log, log_tail: j.log_tail,
        ...(j.when_done ? { when_done: j.when_done } : {}),
      })),
      message: jobs.length === 0
        ? 'You have no background jobs running or ended in the last day.'
        : `${running} running, ${jobs.length - running} ended.${running ? ' You will be woken when each one ends.' : ''}`,
    });
  }

  private async stopBackgroundJob(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    const id = typeof toolCall.arguments.id === 'string' ? toolCall.arguments.id.trim() : '';
    if (!id) return this.error(toolCall, 'id is required: the job id from start_background_job or check_background_jobs.');
    const r = stopJob(ctx.choomId, id);
    console.log(`   ⏹️  stop_background_job ${id}: ${r.message.slice(0, 80)}`);
    return r.ok ? this.success(toolCall, { success: true, message: r.message }) : this.error(toolCall, r.message);
  }

  private async runSshCommand(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    if (!choomHasSshPermission(ctx.choom)) {
      return this.error(toolCall, REMOTE_SSH_DISABLED_MESSAGE);
    }

    const sshRefusal = secretAccessRefusal(String(toolCall.arguments.command || ''), haBaseUrl(ctx));
    if (sshRefusal) {
      console.log(`   🔑 run_ssh_command refused: ${sshRefusal.slice(0, 90)}`);
      return this.error(toolCall, sshRefusal);
    }

    try {
      const timeoutSeconds = toolCall.arguments.timeout_seconds;
      const timeoutMs = typeof timeoutSeconds === 'number'
        ? Math.min(timeoutSeconds * 1000, 600_000)
        : undefined;
      const ssh = new SshExecutor();
      const result = await ssh.run(
        toolCall.arguments.target,
        toolCall.arguments.command,
        timeoutMs,
        toolCall.arguments.port,
      );
      return this.success(toolCall, scrubKnownSecrets(result));
    } catch (err) {
      console.error('   SSH command failed:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `SSH command failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }

  private async runSshCopyFile(toolCall: ToolCall, ctx: SkillHandlerContext): Promise<ToolResult> {
    if (!choomHasSshPermission(ctx.choom)) {
      return this.error(toolCall, REMOTE_SSH_DISABLED_MESSAGE);
    }

    try {
      const timeoutSeconds = toolCall.arguments.timeout_seconds;
      const timeoutMs = typeof timeoutSeconds === 'number'
        ? Math.min(timeoutSeconds * 1000, 600_000)
        : undefined;
      const result = await new SshExecutor().copy({
        direction: toolCall.arguments.direction,
        target: toolCall.arguments.target,
        remotePath: toolCall.arguments.remote_path,
        localPath: toolCall.arguments.local_path,
        timeoutMs,
        port: toolCall.arguments.port,
      });
      console.log(`   🔐 ssh_copy_file ${toolCall.arguments.direction} "${String(toolCall.arguments.remote_path).slice(0, 60)}" ↔ ${result.localPath} exit=${result.exitCode} ${result.durationMs}ms`);
      return this.success(toolCall, {
        ...result,
        message: result.success
          ? `${result.localPath}: ${toolCall.arguments.direction === 'pull' ? 'pulled from' : 'pushed to'} ${String(toolCall.arguments.target)}:${String(toolCall.arguments.remote_path)}`
          : undefined,
      });
    } catch (err) {
      console.error('   SSH copy failed:', err instanceof Error ? err.message : err);
      return this.error(toolCall, `SSH copy failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
  }
}
