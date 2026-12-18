import type { ToolDefinition } from '@/lib/types';

export const tools: ToolDefinition[] = [
  {
    name: 'execute_code',
    description:
      'Execute Python or Node.js code in a sandboxed project workspace. Use when the user asks to run code, test a script, or execute a snippet. Create a venv/project first if packages are needed.',
    parameters: {
      type: 'object',
      properties: {
        project_folder: {
          type: 'string',
          description: 'Project folder name within the workspace (e.g. "my-project")',
        },
        language: {
          type: 'string',
          description: 'Programming language to execute',
          enum: ['python', 'node'],
        },
        code: {
          type: 'string',
          description: 'The code to execute',
        },
        timeout_seconds: {
          type: 'number',
          description: 'Execution timeout in seconds (default 30, max 120)',
        },
      },
      required: ['project_folder', 'language', 'code'],
    },
  },
  {
    name: 'create_venv',
    description:
      'Create a Python virtual environment or initialize a Node.js project in a workspace folder. Do this BEFORE installing packages. Use when setting up a new coding project.',
    parameters: {
      type: 'object',
      properties: {
        project_folder: {
          type: 'string',
          description: 'Project folder name within the workspace (e.g. "my-project")',
        },
        runtime: {
          type: 'string',
          description: 'Runtime to initialize',
          enum: ['python', 'node'],
        },
      },
      required: ['project_folder', 'runtime'],
    },
  },
  {
    name: 'install_package',
    description:
      'Install packages into a project\'s virtual environment (pip) or node_modules (npm). The project must already have a venv or package.json — use create_venv first if needed.',
    parameters: {
      type: 'object',
      properties: {
        project_folder: {
          type: 'string',
          description: 'Project folder name within the workspace (e.g. "my-project")',
        },
        runtime: {
          type: 'string',
          description: 'Package manager runtime',
          enum: ['python', 'node'],
        },
        packages: {
          type: 'array',
          items: { type: 'string' },
          description: 'List of package names to install (e.g. ["requests", "numpy"])',
        },
      },
      required: ['project_folder', 'runtime', 'packages'],
    },
  },
  {
    name: 'run_command',
    description:
      'Run a shell command inside a project workspace folder and wait for it. Use for file operations, running scripts, or any CLI tool. For anything that takes more than a few minutes (a big download, a render, a training run), use start_background_job instead: you are woken when it ends, so never wait with sleep or check in a loop. Use run_ssh_command, not this tool, for remote SSH access. Python venvs are auto-activated if present.',
    parameters: {
      type: 'object',
      properties: {
        project_folder: {
          type: 'string',
          description: 'Project folder name within the workspace (e.g. "my-project")',
        },
        command: {
          type: 'string',
          description: 'Shell command to execute',
        },
        timeout_seconds: {
          type: 'number',
          description: 'Execution timeout in seconds (default 330, max 600). Longer than that: start_background_job.',
        },
      },
      required: ['project_folder', 'command'],
    },
  },
  {
    name: 'start_background_job',
    description:
      'Start a long shell command in the background, in a project folder: a big download, a render, a training run, anything over a few minutes. It keeps running after your turn ends (an app restart doesn\'t stop it). When it ends you are woken with its exit code and the last lines of its log, in the chat where you started it, so you can tell Donny. Don\'t wait for it, don\'t check on it with sleep, and don\'t add nohup, a trailing & or your own log redirection: the job keeps its own log. Up to 3 at once; each is stopped after max_hours. For quick commands use run_command.',
    parameters: {
      type: 'object',
      properties: {
        project_folder: {
          type: 'string',
          description: 'Project folder name within the workspace (e.g. "selfies_eve")',
        },
        command: {
          type: 'string',
          description: 'Shell command to run, e.g. "cd downloads && yt-dlp -f \'bv*+ba\' URL"',
        },
        label: {
          type: 'string',
          description: 'A short name for it, e.g. "Scanner video download"',
        },
        when_done: {
          type: 'string',
          description: 'A note to yourself for when it ends: what to check and who to tell, e.g. "check the mp4 plays; tell Donny it is in selfies_eve/downloads"',
        },
        max_hours: {
          type: 'number',
          description: 'Stop it if it runs longer than this (default 12, max 72: up to three days for a long watch or study)',
        },
      },
      required: ['project_folder', 'command'],
    },
  },
  {
    name: 'check_background_jobs',
    description:
      'See your background jobs: running or ended (in the last day), how long, exit code, and the last lines of each log. Give id for one job. You are woken when a job ends, so use this only when Donny asks how one is going or you need its progress now, never in a loop.',
    parameters: {
      type: 'object',
      properties: {
        id: {
          type: 'string',
          description: 'One job id, e.g. "bj_1a2b3c4d" (leave out for all of yours)',
        },
      },
    },
  },
  {
    name: 'stop_background_job',
    description:
      'Stop one of your running background jobs, and everything it started. You are not woken for a job you stopped.',
    parameters: {
      type: 'object',
      properties: {
        id: {
          type: 'string',
          description: 'The job id from start_background_job or check_background_jobs, e.g. "bj_1a2b3c4d"',
        },
      },
      required: ['id'],
    },
  },
  {
    name: 'run_ssh_command',
    description:
      'Run a non-interactive command on a remote computer through this machine\'s OpenSSH client. Available only when this Choom\'s Remote SSH permission is enabled. Uses existing SSH keys and known hosts; never request or send passwords.',
    parameters: {
      type: 'object',
      properties: {
        target: {
          type: 'string',
          description: 'SSH target, such as "developer@192.0.2.42" or a configured SSH host alias',
        },
        command: {
          type: 'string',
          description: 'Non-interactive shell command to execute on the remote computer',
        },
        port: {
          type: 'number',
          description: 'Optional SSH port (default 22)',
        },
        timeout_seconds: {
          type: 'number',
          description: 'Execution timeout in seconds (default 330, max 600)',
        },
      },
      required: ['target', 'command'],
    },
  },
  {
    name: 'ssh_copy_file',
    description:
      'Copy a file between this machine\'s Choom workspace and a remote computer (binary-safe, via scp). direction="pull" brings a remote file INTO the workspace; direction="push" sends a workspace file OUT to the remote host. Available only when this Choom\'s Remote SSH permission is enabled.',
    parameters: {
      type: 'object',
      properties: {
        direction: {
          type: 'string',
          enum: ['pull', 'push'],
          description: '"pull" = remote → workspace, "push" = workspace → remote',
        },
        target: {
          type: 'string',
          description: 'SSH target, such as "developer@192.0.2.42" or a configured SSH host alias',
        },
        remote_path: {
          type: 'string',
          description: 'Plain absolute or ~-relative path on the remote computer (no shell metacharacters)',
        },
        local_path: {
          type: 'string',
          description: 'Workspace-relative path, e.g. "myproject/data.bin" (pull destination or push source)',
        },
        port: {
          type: 'number',
          description: 'Optional SSH port (default 22)',
        },
        timeout_seconds: {
          type: 'number',
          description: 'Transfer timeout in seconds (default 330, max 600)',
        },
      },
      required: ['direction', 'target', 'remote_path', 'local_path'],
    },
  },
];
