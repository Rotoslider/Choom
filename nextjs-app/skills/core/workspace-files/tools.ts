import type { ToolDefinition } from '@/lib/types';

export const tools: ToolDefinition[] = [
  {
    name: 'workspace_write_file',
    description:
      'Write or overwrite a file in the project workspace (to ADD to an existing file, pass append=true; without it the whole file is replaced — the old version is kept and workspace_restore_file brings it back). Supports .md, .txt, .json, .py, .ts, .tsx, .js, .jsx, .html, .css, .csv, .tsv, .sh, .bash, .yaml, .yml, .xml, .sql, .toml, .ini, .cfg, .r, .ipynb, .log extensions. Parent directories are created automatically.',
    parameters: {
      type: 'object',
      properties: {
        path: {
          type: 'string',
          description: 'Relative path within the workspace (e.g. "my_project/notes.md")',
        },
        content: {
          type: 'string',
          description: 'File content to write',
        },
        append: {
          type: 'boolean',
          description: 'true = add content to the end of the file instead of replacing it (starts the file if it does not exist). Write a long file in parts this way — a few hundred lines per call.',
        },
      },
      required: ['path', 'content'],
    },
  },
  {
    name: 'workspace_read_file',
    description:
      'Read the contents of a file in the project workspace. Returns the full text content.',
    parameters: {
      type: 'object',
      properties: {
        path: {
          type: 'string',
          description: 'Relative path within the workspace (e.g. "my_project/notes.md")',
        },
      },
      required: ['path'],
    },
  },
  {
    name: 'workspace_list_files',
    description:
      'List files and folders in the project workspace. Omit path for the map of all projects (one level, each folder with a count of what is inside); pass a path to open a folder two levels deep, or depth (up to 4) to see deeper.',
    parameters: {
      type: 'object',
      properties: {
        path: {
          type: 'string',
          description: 'Relative directory path to list (omit for workspace root)',
        },
        depth: {
          type: 'number',
          description: 'How many folder levels to descend (default 2, max 4)',
        },
      },
    },
  },
  {
    name: 'workspace_create_folder',
    description:
      'Create a new folder (and any parent directories) in the project workspace. Use underscores instead of spaces.',
    parameters: {
      type: 'object',
      properties: {
        path: {
          type: 'string',
          description: 'Relative folder path to create (e.g. "my_project/subfolder")',
        },
      },
      required: ['path'],
    },
  },
  {
    name: 'workspace_delete_file',
    description:
      'Delete a file from the project workspace. Cannot delete directories — only files. The deleted file is kept and workspace_restore_file brings it back.',
    parameters: {
      type: 'object',
      properties: {
        path: {
          type: 'string',
          description: 'Relative path of the file to delete',
        },
      },
      required: ['path'],
    },
  },
  {
    name: 'workspace_restore_file',
    description:
      'Undo a file mistake: bring back an earlier version of a workspace file, or a file that was deleted. Every time a file is replaced (workspace_write_file without append) or deleted, the old one is kept. With only `path`, restores the newest kept version that differs from the file now. list=true shows the kept versions without changing anything; give a folder as `path` to see which files in it (deleted ones too) can be restored. A restore can itself be undone the same way.',
    parameters: {
      type: 'object',
      properties: {
        path: {
          type: 'string',
          description: 'Relative path of the file (e.g. "selfies_eve/growth_journal.md"), or a folder to see what can be restored in it.',
        },
        version: {
          type: 'string',
          description: 'Optional: the stamp of the version to restore, copied from list=true (e.g. "2026-12-14T07-31-05-123Z").',
        },
        list: {
          type: 'boolean',
          description: 'Optional: true only lists the kept versions of this file.',
        },
      },
      required: ['path'],
    },
  },
  {
    name: 'workspace_create_project',
    description:
      'Create a new project with a folder and .choom-project.json metadata file. Use this BEFORE writing any project files. The project will appear in the Projects tab.',
    parameters: {
      type: 'object',
      properties: {
        name: {
          type: 'string',
          description: 'Project name in snake_case (e.g. "react_server_components", "email_validator"). Used as the folder name.',
        },
        description: {
          type: 'string',
          description: 'Brief description of the project goal',
        },
        assigned_choom: {
          type: 'string',
          description: 'Name of the Choom managing this project (e.g. "Aloy")',
        },
      },
      required: ['name', 'description'],
    },
  },
  {
    name: 'workspace_rename_project',
    description:
      'Rename a project folder in the workspace. Updates the folder name and project metadata.',
    parameters: {
      type: 'object',
      properties: {
        old_name: {
          type: 'string',
          description: 'Current project folder name',
        },
        new_name: {
          type: 'string',
          description: 'New project name (spaces will be converted to underscores)',
        },
      },
      required: ['old_name', 'new_name'],
    },
  },
];
