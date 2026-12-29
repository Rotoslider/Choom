'use client';

import React, { useEffect, useState, useMemo, useCallback, useRef } from 'react';
import NextImage from 'next/image';
import { RefreshCw, Info, Save, X, Plus, Trash2, Wand2, Check, AlertCircle, Loader2, ImagePlus } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Slider } from '@/components/ui/slider';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Separator } from '@/components/ui/separator';
import type { Choom, ChoomPermissions, LoraConfig, ImageModeSettings, ImageSize, ImageAspect, LLMProviderConfig, CheckpointType, ReferenceImage, ImageEngine } from '@/lib/types';
import { IMAGE_SIZES, IMAGE_ASPECTS, computeImageDimensions, HIRES_FIX_DEFAULTS } from '@/lib/types';
import { useLiveModels } from '@/lib/hooks/use-live-models';
import { requestModelList } from '@/lib/model-list-request';
import { Switch } from '@/components/ui/switch';
import { useAppStore } from '@/lib/store';
import { cn } from '@/lib/utils';
import { normalizeChoomPermissions } from '@/lib/choom-permissions';

interface ChoomEditPanelProps {
  choom: Choom | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSave: (choom: Partial<Choom>) => Promise<void>;
  onDelete?: (id: string) => Promise<void>;
}

interface ModelOption {
  id: string;
  name: string;
  loaded?: boolean;
}

interface VoiceOption {
  id: string;
  name: string;
}

interface CheckpointOption {
  id: string;
  name: string;
  type: CheckpointType;
}

interface ModuleOption {
  id: string;
  name: string;
  kind: 'vae' | 'text_encoder' | 'other';
}

interface LoraOption {
  id: string;
  name: string;
  path: string;
  category: 'pony' | 'flux' | 'other';
}

interface SamplerOption {
  id: string;
  name: string;
}

interface SchedulerOption {
  id: string;
  name: string;
}

// Default empty mode settings
const emptyModeSettings: ImageModeSettings = {
  checkpoint: undefined,
  checkpointType: undefined,
  loras: [],
  negativePrompt: undefined,
  promptPrefix: undefined,
  promptSuffix: undefined,
  sampler: undefined,
  scheduler: undefined,
  steps: undefined,
  cfgScale: undefined,
  distilledCfg: undefined,
  width: undefined,
  height: undefined,
};

// IMPORTANT: This component is defined OUTSIDE ChoomEditPanel to prevent
// re-mounting on every parent state change (which causes input focus loss)
// Klein's own settings, dimmed while this Choom's pictures come from MiniMax H3 Image (one fixed recipe):
// kept, and still editable, for when she's on Klein again.
function KleinOnly({ off, children }: { off: boolean; children: React.ReactNode }) {
  if (!off) return <>{children}</>;
  return (
    <div className="space-y-4 opacity-50" title="Klein only: not used while her pictures come from H3 Image">
      <p className="text-[11px] uppercase tracking-wide text-muted-foreground">Klein only (not used with H3 Image)</p>
      {children}
    </div>
  );
}

interface ImageModeSettingsEditorProps {
  kleinOff?: boolean;
  mode: 'general' | 'selfPortrait';
  choomId: string;
  settings: ImageModeSettings & { characterPrompt?: string };
  onSettingsChange: (updates: Partial<ImageModeSettings & { characterPrompt?: string }>) => void;
  checkpoints: CheckpointOption[];
  availableLoras: LoraOption[];
  samplers: SamplerOption[];
  schedulers: SchedulerOption[];
  modules: ModuleOption[];
}

function ImageModeSettingsEditor({
  kleinOff,
  mode,
  choomId,
  settings: modeSettings,
  onSettingsChange,
  checkpoints,
  availableLoras,
  samplers,
  schedulers,
  modules,
}: ImageModeSettingsEditorProps) {
  const currentCheckpointType = useMemo(() => {
    const cp = checkpoints.find(c => c.id === modeSettings.checkpoint);
    return cp?.type || 'other';
  }, [modeSettings.checkpoint, checkpoints]);

  const filteredLoras = useMemo(() => {
    if (currentCheckpointType === 'other') return availableLoras;
    return availableLoras.filter(l => l.category === currentCheckpointType || l.category === 'other');
  }, [currentCheckpointType, availableLoras]);

  const addLora = useCallback(() => {
    onSettingsChange({
      loras: [...(modeSettings.loras || []), { name: '', weight: 1.0 }]
    });
  }, [modeSettings.loras, onSettingsChange]);

  const updateLora = useCallback((index: number, updates: Partial<LoraConfig>) => {
    onSettingsChange({
      loras: (modeSettings.loras || []).map((l, i) => i === index ? { ...l, ...updates } : l)
    });
  }, [modeSettings.loras, onSettingsChange]);

  const removeLora = useCallback((index: number) => {
    onSettingsChange({
      loras: (modeSettings.loras || []).filter((_, i) => i !== index)
    });
  }, [modeSettings.loras, onSettingsChange]);

  // --- Reference images -------------------------------------------------
  // Uploads land on disk immediately (so we can show a thumbnail); the
  // descriptor is only persisted when the panel is saved.
  const [refUploading, setRefUploading] = useState(false);
  const [refError, setRefError] = useState<string | null>(null);
  const refInputId = `reference-file-input-${mode}`;
  const references = useMemo(() => modeSettings.referenceImages || [], [modeSettings.referenceImages]);

  const uploadReferences = useCallback(async (files: FileList | File[]) => {
    const list = Array.from(files).filter(f => f.type.startsWith('image/'));
    if (list.length === 0) return;

    setRefUploading(true);
    setRefError(null);
    const added: ReferenceImage[] = [];
    try {
      for (const file of list) {
        const body = new FormData();
        body.append('file', file);
        body.append('label', file.name.replace(/\.[^.]+$/, '').slice(0, 80));
        const res = await fetch(`/api/chooms/${choomId}/reference-images`, { method: 'POST', body });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || `Upload failed (${res.status})`);
        added.push(data.reference as ReferenceImage);
      }
      if (added.length > 0) {
        onSettingsChange({ referenceImages: [...references, ...added] });
      }
    } catch (err) {
      setRefError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setRefUploading(false);
    }
  }, [choomId, references, onSettingsChange]);

  const updateReference = useCallback((id: string, updates: Partial<ReferenceImage>) => {
    onSettingsChange({
      referenceImages: references.map(r => r.id === id ? { ...r, ...updates } : r),
    });
  }, [references, onSettingsChange]);

  const removeReference = useCallback(async (ref: ReferenceImage) => {
    onSettingsChange({ referenceImages: references.filter(r => r.id !== ref.id) });
    // Best-effort file cleanup; the settings entry is the source of truth.
    fetch(`/api/chooms/${choomId}/reference-images?file=${encodeURIComponent(ref.file)}`, {
      method: 'DELETE',
    }).catch(() => {});
  }, [choomId, references, onSettingsChange]);

  // --- Additional modules (VAE / text encoder) --------------------------
  const selectedModules = useMemo(() => modeSettings.modules || [], [modeSettings.modules]);

  const toggleModule = useCallback((name: string) => {
    const next = selectedModules.includes(name)
      ? selectedModules.filter(m => m !== name)
      : [...selectedModules, name];
    onSettingsChange({ modules: next.length > 0 ? next : undefined });
  }, [selectedModules, onSettingsChange]);

  return (
    <div className="space-y-4">
      {/* Character Prompt - only for self-portrait */}
      {mode === 'selfPortrait' && (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium">Character Description</label>
            <Tooltip>
              <TooltipTrigger asChild>
                <Info className="h-3.5 w-3.5 text-muted-foreground cursor-help" />
              </TooltipTrigger>
              <TooltipContent>
                <p className="max-w-xs">
                  Base prompt describing what this Choom looks like. This will be prepended to all self-portrait generations.
                </p>
              </TooltipContent>
            </Tooltip>
          </div>
          <Textarea
            value={modeSettings.characterPrompt || ''}
            onChange={(e) => onSettingsChange({ characterPrompt: e.target.value })}
            placeholder="e.g., anime girl with long purple hair, blue eyes, detailed face..."
            rows={3}
            className="hover:border-primary/50 transition-colors resize-none"
          />
        </div>
      )}

      <KleinOnly off={!!kleinOff}>
      {/* Checkpoint */}
      <div className="space-y-2">
        <div className="flex items-center gap-2">
          <label className="text-sm font-medium">Checkpoint</label>
          <Tooltip>
            <TooltipTrigger asChild>
              <Info className="h-3.5 w-3.5 text-muted-foreground cursor-help" />
            </TooltipTrigger>
            <TooltipContent>
              <p>SD checkpoint to use for {mode === 'selfPortrait' ? 'self-portraits' : 'general images'}</p>
            </TooltipContent>
          </Tooltip>
        </div>
        {checkpoints.length > 0 ? (
          <Select
            value={modeSettings.checkpoint || '__default__'}
            onValueChange={(v) => onSettingsChange({ checkpoint: v === '__default__' ? undefined : v })}
          >
            <SelectTrigger className="hover:border-primary/50 transition-colors">
              <SelectValue placeholder="Use default checkpoint" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__default__">Use default checkpoint</SelectItem>
              {['klein', 'flux', 'pony', 'other'].map((type) => {
                const typeCheckpoints = checkpoints.filter(cp => cp.type === type);
                if (typeCheckpoints.length === 0) return null;
                return (
                  <React.Fragment key={type}>
                    <SelectItem value={`__header_${type}__`} disabled className="font-semibold uppercase text-xs text-muted-foreground">
                      {type} ({typeCheckpoints.length})
                    </SelectItem>
                    {typeCheckpoints.map((cp) => (
                      <SelectItem key={cp.id} value={cp.id}>
                        <span className="flex items-center gap-2">
                          {cp.name}
                          <span className={cn(
                            'px-1 py-0.5 text-[10px] rounded',
                            cp.type === 'pony' ? 'bg-pink-500/10 text-pink-500' :
                            cp.type === 'flux' ? 'bg-blue-500/10 text-blue-500' :
                            cp.type === 'klein' ? 'bg-emerald-500/10 text-emerald-500' :
                            'bg-muted text-muted-foreground'
                          )}>
                            {cp.type}
                          </span>
                        </span>
                      </SelectItem>
                    ))}
                  </React.Fragment>
                );
              })}
            </SelectContent>
          </Select>
        ) : (
          <Input
            value={modeSettings.checkpoint || ''}
            onChange={(e) => onSettingsChange({ checkpoint: e.target.value || undefined })}
            placeholder="Leave empty to use default"
            className="hover:border-primary/50 transition-colors"
          />
        )}
      </div>

      {/* Additional Modules (VAE / text encoder) */}
      <div className="space-y-2">
        <div className="flex items-center gap-2">
          <label className="text-sm font-medium">Additional Modules</label>
          <Tooltip>
            <TooltipTrigger asChild>
              <Info className="h-3.5 w-3.5 text-muted-foreground cursor-help" />
            </TooltipTrigger>
            <TooltipContent>
              <p className="max-w-xs">
                VAE and text-encoder files loaded with the checkpoint. Leave all unchecked to
                auto-pick defaults for the checkpoint type — Flux.2 Klein needs a Flux.2 VAE and a
                Qwen3 encoder, which are different from Flux.1&apos;s ae + clip_l + t5xxl.
              </p>
            </TooltipContent>
          </Tooltip>
          {selectedModules.length > 0 && (
            <span className="px-2 py-0.5 text-xs rounded-full bg-emerald-500/10 text-emerald-500">
              {selectedModules.length} selected
            </span>
          )}
        </div>
        {modules.length > 0 ? (
          <div className="rounded-md border border-border divide-y divide-border max-h-44 overflow-y-auto">
            {(['vae', 'text_encoder', 'other'] as const).map((kind) => {
              const group = modules.filter(m => m.kind === kind);
              if (group.length === 0) return null;
              return (
                <div key={kind} className="p-2 space-y-1">
                  <p className="text-[10px] uppercase tracking-wide text-muted-foreground">
                    {kind === 'text_encoder' ? 'text encoder' : kind}
                  </p>
                  {group.map((m) => (
                    <label
                      key={m.id}
                      className="flex items-center gap-2 text-xs cursor-pointer hover:text-primary transition-colors"
                    >
                      <input
                        type="checkbox"
                        className="accent-primary"
                        checked={selectedModules.includes(m.id)}
                        onChange={() => toggleModule(m.id)}
                      />
                      <span className="truncate">{m.name}</span>
                    </label>
                  ))}
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-xs text-muted-foreground">
            No modules reported by Forge — defaults for the checkpoint type will be used.
          </p>
        )}
      </div>

      {/* LoRAs */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium">LoRAs</label>
            {currentCheckpointType !== 'other' && (
              <span className={cn(
                'px-2 py-0.5 text-xs rounded-full',
                currentCheckpointType === 'pony' ? 'bg-pink-500/10 text-pink-500' : 'bg-blue-500/10 text-blue-500'
              )}>
                {filteredLoras.length} {currentCheckpointType} LoRAs
              </span>
            )}
          </div>
          <Button variant="ghost" size="sm" onClick={addLora}>
            <Plus className="h-4 w-4 mr-1" />
            Add
          </Button>
        </div>
        {(modeSettings.loras || []).map((lora, index) => (
          <div key={index} className="flex items-center gap-2">
            {filteredLoras.length > 0 ? (
              <Select
                value={lora.name || ''}
                onValueChange={(v) => updateLora(index, { name: v })}
              >
                <SelectTrigger className="flex-1">
                  <SelectValue placeholder="Select LoRA" />
                </SelectTrigger>
                <SelectContent>
                  {filteredLoras.map((l) => (
                    <SelectItem key={l.id} value={l.id}>{l.name}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <Input
                value={lora.name}
                onChange={(e) => updateLora(index, { name: e.target.value })}
                placeholder="LoRA name"
                className="flex-1"
              />
            )}
            <div className="flex items-center gap-2 w-32">
              <Slider
                value={[lora.weight]}
                onValueChange={([v]) => updateLora(index, { weight: v })}
                min={0}
                max={2}
                step={0.1}
                className="flex-1"
              />
              <span className="text-xs w-8">{lora.weight}</span>
            </div>
            <Button variant="ghost" size="sm" onClick={() => removeLora(index)}>
              <Trash2 className="h-4 w-4 text-destructive" />
            </Button>
          </div>
        ))}
      </div>
      </KleinOnly>

      {/* Reference Images */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium">Reference Images</label>
            <Tooltip>
              <TooltipTrigger asChild>
                <Info className="h-3.5 w-3.5 text-muted-foreground cursor-help" />
              </TooltipTrigger>
              <TooltipContent>
                <p className="max-w-xs">
                  Character sheets or face crops that edit-capable models (Flux.2 Klein,
                  Flux.1 Kontext, Qwen-Image-Edit) use to keep the same character across images —
                  the job a character LoRA used to do, with no LoRA to load.
                  Ignored by models that don&apos;t support references.
                </p>
              </TooltipContent>
            </Tooltip>
            {references.length > 0 && (
              <span className="px-2 py-0.5 text-xs rounded-full bg-emerald-500/10 text-emerald-500">
                {references.filter(r => r.enabled !== false).length}/{references.length} active
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <input
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              id={refInputId}
              onChange={(e) => {
                if (e.target.files) uploadReferences(e.target.files);
                e.target.value = '';
              }}
            />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={refUploading}
              onClick={() => document.getElementById(refInputId)?.click()}
            >
              {refUploading
                ? <Loader2 className="h-4 w-4 mr-1 animate-spin" />
                : <ImagePlus className="h-4 w-4 mr-1" />}
              Add
            </Button>
          </div>
        </div>

        {refError && (
          <p className="text-xs text-destructive flex items-center gap-1">
            <AlertCircle className="h-3 w-3" /> {refError}
          </p>
        )}

        <div
          className={cn(
            'border-2 border-dashed rounded-lg p-3 transition-colors',
            references.length === 0 && 'text-center cursor-pointer hover:border-primary/50'
          )}
          onDragOver={(e) => { e.preventDefault(); e.currentTarget.classList.add('border-primary'); }}
          onDragLeave={(e) => { e.currentTarget.classList.remove('border-primary'); }}
          onDrop={(e) => {
            e.preventDefault();
            e.currentTarget.classList.remove('border-primary');
            if (e.dataTransfer.files) uploadReferences(e.dataTransfer.files);
          }}
          onClick={() => { if (references.length === 0) document.getElementById(refInputId)?.click(); }}
        >
          {references.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              Drop character sheets here or click to browse
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2">
              {references.map((ref) => (
                <div
                  key={ref.id}
                  className={cn(
                    'relative rounded-md overflow-hidden border bg-muted transition-opacity',
                    ref.enabled === false ? 'opacity-40 border-border' : 'border-primary/40'
                  )}
                >
                  <div className="relative w-full aspect-square">
                    <NextImage
                      src={`/api/chooms/${choomId}/reference-images/${ref.file}`}
                      alt={ref.label || 'Reference image'}
                      fill
                      unoptimized
                      className="object-cover"
                    />
                  </div>
                  <Button
                    type="button"
                    variant="destructive"
                    size="sm"
                    className="absolute top-1 right-1 h-5 w-5 p-0 rounded-full"
                    onClick={(e) => { e.stopPropagation(); removeReference(ref); }}
                  >
                    <X className="h-3 w-3" />
                  </Button>
                  <div className="p-1 space-y-1">
                    <Input
                      value={ref.label || ''}
                      onChange={(e) => updateReference(ref.id, { label: e.target.value })}
                      placeholder="Label"
                      className="h-6 text-[11px] px-1"
                      onClick={(e) => e.stopPropagation()}
                    />
                    <label className="flex items-center gap-1 text-[10px] text-muted-foreground cursor-pointer">
                      <input
                        type="checkbox"
                        className="accent-primary"
                        checked={ref.enabled !== false}
                        onChange={(e) => { e.stopPropagation(); updateReference(ref.id, { enabled: e.target.checked }); }}
                      />
                      Use
                    </label>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {references.length > 0 && (
          <div className="flex items-center gap-2">
            <label className="text-xs text-muted-foreground whitespace-nowrap">Reference detail</label>
            <Select
              value={String(modeSettings.referenceMaxDim ?? 1024)}
              onValueChange={(v) => onSettingsChange({ referenceMaxDim: parseInt(v) })}
            >
              <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                {[512, 768, 1024, 1280, 1536].map(px => (
                  <SelectItem key={px} value={String(px)}>
                    {px}px{px === 1024 ? ' (default)' : ''}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Tooltip>
              <TooltipTrigger asChild>
                <Info className="h-3.5 w-3.5 text-muted-foreground cursor-help shrink-0" />
              </TooltipTrigger>
              <TooltipContent>
                <p className="max-w-xs">
                  Longest side each reference is scaled to before encoding. Higher keeps more facial
                  detail but costs VRAM and time — on a multi-panel character sheet the face is only
                  a fraction of those pixels, so a tight face crop often works better than raising this.
                </p>
              </TooltipContent>
            </Tooltip>
          </div>
        )}
      </div>

      {/* Prompt Prefix/Suffix */}
      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-2">
          <label className="text-sm font-medium">Prompt Prefix</label>
          <Input
            value={modeSettings.promptPrefix || ''}
            onChange={(e) => onSettingsChange({ promptPrefix: e.target.value || undefined })}
            placeholder="Added before prompt"
            className="hover:border-primary/50 transition-colors"
          />
        </div>
        <div className="space-y-2">
          <label className="text-sm font-medium">Prompt Suffix</label>
          <Input
            value={modeSettings.promptSuffix || ''}
            onChange={(e) => onSettingsChange({ promptSuffix: e.target.value || undefined })}
            placeholder="Added after prompt"
            className="hover:border-primary/50 transition-colors"
          />
        </div>
      </div>

      <KleinOnly off={!!kleinOff}>
      {/* Negative Prompt */}
      <div className="space-y-2">
        <label className="text-sm font-medium">Negative Prompt</label>
        <Textarea
          value={modeSettings.negativePrompt || ''}
          onChange={(e) => onSettingsChange({ negativePrompt: e.target.value || undefined })}
          placeholder="e.g., blurry, low quality, deformed..."
          rows={2}
          className="hover:border-primary/50 transition-colors resize-none"
        />
      </div>
      </KleinOnly>

      <Separator />

      {/* Generation Parameters */}
      <div className="space-y-4">
        <h4 className="text-sm font-medium">Generation Parameters</h4>

        <KleinOnly off={!!kleinOff}>
        {/* Sampler & Scheduler */}
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-2">
            <label className="text-sm font-medium">Sampler</label>
            {samplers.length > 0 ? (
              <Select
                value={modeSettings.sampler || '__default__'}
                onValueChange={(v) => onSettingsChange({ sampler: v === '__default__' ? undefined : v })}
              >
                <SelectTrigger><SelectValue placeholder="Default" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="__default__">Default</SelectItem>
                  {samplers.map((s) => <SelectItem key={s.id} value={s.id}>{s.name}</SelectItem>)}
                </SelectContent>
              </Select>
            ) : (
              <Input
                value={modeSettings.sampler || ''}
                onChange={(e) => onSettingsChange({ sampler: e.target.value || undefined })}
                placeholder="e.g., Euler a"
              />
            )}
          </div>
          <div className="space-y-2">
            <label className="text-sm font-medium">Scheduler</label>
            {schedulers.length > 0 ? (
              <Select
                value={modeSettings.scheduler || '__default__'}
                onValueChange={(v) => onSettingsChange({ scheduler: v === '__default__' ? undefined : v })}
              >
                <SelectTrigger><SelectValue placeholder="Default" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="__default__">Default</SelectItem>
                  {schedulers.map((s) => <SelectItem key={s.id} value={s.id}>{s.name}</SelectItem>)}
                </SelectContent>
              </Select>
            ) : (
              <Input
                value={modeSettings.scheduler || ''}
                onChange={(e) => onSettingsChange({ scheduler: e.target.value || undefined })}
                placeholder="e.g., Normal"
              />
            )}
          </div>
        </div>

        {/* Steps & CFG */}
        <div className="grid grid-cols-3 gap-4">
          <div className="space-y-2">
            <label className="text-sm font-medium">Steps</label>
            <Input
              type="number"
              value={modeSettings.steps ?? ''}
              onChange={(e) => onSettingsChange({ steps: e.target.value ? parseInt(e.target.value) : undefined })}
              placeholder="Default"
              min={1}
              max={150}
            />
          </div>
          <div className="space-y-2">
            <label className="text-sm font-medium">CFG Scale</label>
            <Input
              type="number"
              value={modeSettings.cfgScale ?? ''}
              onChange={(e) => onSettingsChange({ cfgScale: e.target.value ? parseFloat(e.target.value) : undefined })}
              placeholder="Default"
              min={1}
              max={30}
              step={0.5}
            />
          </div>
          <div className="space-y-2">
            <label className="text-sm font-medium">Distilled CFG</label>
            <Input
              type="number"
              value={modeSettings.distilledCfg ?? ''}
              onChange={(e) => onSettingsChange({ distilledCfg: e.target.value ? parseFloat(e.target.value) : undefined })}
              placeholder="Default"
              min={1}
              max={10}
              step={0.5}
            />
          </div>
        </div>

        </KleinOnly>
        {/* Size & Aspect Presets */}
        <Separator />
        <h4 className="text-sm font-medium">Size & Aspect Presets</h4>
        <p className="text-xs text-muted-foreground">
          Use presets for automatic dimension calculation, or override with manual Width/Height below.
        </p>
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-2">
            <label className="text-sm font-medium">Default Size</label>
            <Select
              value={modeSettings.size || '__default__'}
              onValueChange={(v) => onSettingsChange({ size: v === '__default__' ? undefined : v as ImageSize })}
            >
              <SelectTrigger><SelectValue placeholder="Default" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="__default__">Default</SelectItem>
                {(Object.entries(IMAGE_SIZES) as [ImageSize, number][]).map(([key, px]) => (
                  <SelectItem key={key} value={key}>{key} ({px}px)</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <label className="text-sm font-medium">Default Aspect</label>
            <Select
              value={modeSettings.aspect || '__default__'}
              onValueChange={(v) => onSettingsChange({ aspect: v === '__default__' ? undefined : v as ImageAspect })}
            >
              <SelectTrigger><SelectValue placeholder="Default" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="__default__">Default</SelectItem>
                {(Object.entries(IMAGE_ASPECTS) as [ImageAspect, { label: string }][]).map(([key, { label }]) => {
                  return <SelectItem key={key} value={key}>{label}</SelectItem>;
                })}
              </SelectContent>
            </Select>
          </div>
        </div>

        {/* Preview computed dimensions */}
        {modeSettings.size && modeSettings.aspect && (
          <p className="text-xs text-muted-foreground">
            Computed: {computeImageDimensions(modeSettings.size, modeSettings.aspect).width} x {computeImageDimensions(modeSettings.size, modeSettings.aspect).height}px
          </p>
        )}

        {/* Upscale & Choom Decides */}
        <div className="flex items-center justify-between">
          <div className="space-y-0.5">
            <label className="text-sm font-medium">2x Upscaling</label>
            <p className="text-xs text-muted-foreground">
              Upscale images 2x using Lanczos after generation
            </p>
          </div>
          <Switch
            checked={modeSettings.upscale || false}
            onCheckedChange={(checked) => onSettingsChange({ upscale: checked || undefined })}
          />
        </div>

        <KleinOnly off={!!kleinOff}>
        {/* Hires-fix */}
        <div className="flex items-center justify-between">
          <div className="space-y-0.5">
            <label className="text-sm font-medium">Hires Fix</label>
            <p className="text-xs text-muted-foreground">
              Second denoising pass at scale (latent upscale) with the references still
              attached. Not recommended for Flux.2 Klein — it smears dark grime on skin and
              clothes; use the xx-large size instead, which gives faces the pixels in one
              clean pass. Denoise 0.45–0.50: lower ghosts, higher drifts from the references.
              Replaces 2x Upscaling when both are on.
            </p>
          </div>
          <Switch
            checked={modeSettings.hiresFix || false}
            onCheckedChange={(checked) => onSettingsChange({ hiresFix: checked || undefined })}
          />
        </div>
        {modeSettings.hiresFix && (
          <div className="grid grid-cols-3 gap-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">Scale</label>
              <Input
                type="number"
                value={modeSettings.hiresScale ?? ''}
                onChange={(e) => onSettingsChange({ hiresScale: e.target.value ? parseFloat(e.target.value) : undefined })}
                placeholder={String(HIRES_FIX_DEFAULTS.scale)}
                min={1.1}
                max={3}
                step={0.1}
              />
            </div>
            <div className="space-y-2">
              <label className="text-sm font-medium">Denoise</label>
              <Input
                type="number"
                value={modeSettings.hiresDenoise ?? ''}
                onChange={(e) => onSettingsChange({ hiresDenoise: e.target.value ? parseFloat(e.target.value) : undefined })}
                placeholder={String(HIRES_FIX_DEFAULTS.denoise)}
                min={0.4}
                max={0.7}
                step={0.05}
              />
            </div>
            <div className="space-y-2">
              <label className="text-sm font-medium">Hires Steps</label>
              <Input
                type="number"
                value={modeSettings.hiresSteps ?? ''}
                onChange={(e) => onSettingsChange({ hiresSteps: e.target.value ? parseInt(e.target.value) : undefined })}
                placeholder={String(HIRES_FIX_DEFAULTS.steps)}
                min={1}
                max={50}
              />
            </div>
          </div>
        )}

        <div className="flex items-center justify-between">
          <div className="space-y-0.5">
            <label className="text-sm font-medium">Choom Decides Size</label>
            <p className="text-xs text-muted-foreground">
              Let the Choom pick the size preset per image. Off: the Default Size above is
              enforced even if the Choom asks for another.
            </p>
          </div>
          <Switch
            checked={modeSettings.choomDecidesSize ?? modeSettings.choomDecides ?? false}
            onCheckedChange={(checked) => onSettingsChange({ choomDecidesSize: checked, choomDecidesAspect: modeSettings.choomDecidesAspect ?? modeSettings.choomDecides ?? false, choomDecides: undefined })}
          />
        </div>

        <div className="flex items-center justify-between">
          <div className="space-y-0.5">
            <label className="text-sm font-medium">Choom Decides Aspect</label>
            <p className="text-xs text-muted-foreground">
              Let the Choom pick portrait, landscape, square, etc. per image. Off: the Default
              Aspect above is enforced.
            </p>
          </div>
          <Switch
            checked={modeSettings.choomDecidesAspect ?? modeSettings.choomDecides ?? false}
            onCheckedChange={(checked) => onSettingsChange({ choomDecidesAspect: checked, choomDecidesSize: modeSettings.choomDecidesSize ?? modeSettings.choomDecides ?? false, choomDecides: undefined })}
          />
        </div>

        </KleinOnly>

        <Separator />

        {/* Manual Width & Height Override */}
        <h4 className="text-sm font-medium">Manual Dimensions Override</h4>
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-2">
            <label className="text-sm font-medium">Width</label>
            <Select
              value={modeSettings.width ? String(modeSettings.width) : '__default__'}
              onValueChange={(v) => onSettingsChange({ width: v === '__default__' ? undefined : parseInt(v) })}
            >
              <SelectTrigger><SelectValue placeholder="Default" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="__default__">Default</SelectItem>
                {[512, 768, 896, 1024, 1152, 1280, 1344].map(w => (
                  <SelectItem key={w} value={String(w)}>{w}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <label className="text-sm font-medium">Height</label>
            <Select
              value={modeSettings.height ? String(modeSettings.height) : '__default__'}
              onValueChange={(v) => onSettingsChange({ height: v === '__default__' ? undefined : parseInt(v) })}
            >
              <SelectTrigger><SelectValue placeholder="Default" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="__default__">Default</SelectItem>
                {[512, 768, 896, 1024, 1152, 1280, 1344].map(h => (
                  <SelectItem key={h} value={String(h)}>{h}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ChoomEditPanel({ choom, open, onOpenChange, onSave, onDelete }: ChoomEditPanelProps) {
  // Get settings for endpoints
  const { settings } = useAppStore();

  // Basic info
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [systemPrompt, setSystemPrompt] = useState('');
  const [avatarUrl, setAvatarUrl] = useState('');
  const [companionId, setCompanionId] = useState('');
  const [voiceId, setVoiceId] = useState('');
  const [ttsProviderId, setTtsProviderId] = useState('');
  const [llmModel, setLlmModel] = useState('');
  const [llmEndpoint, setLlmEndpoint] = useState('');
  const [llmProviderId, setLlmProviderId] = useState('');
  const [llmTimeoutSec, setLlmTimeoutSec] = useState('');
  const [llmFallbackModel1, setLlmFallbackModel1] = useState('');
  const [llmFallbackProvider1, setLlmFallbackProvider1] = useState('');
  const [llmFallbackModel2, setLlmFallbackModel2] = useState('');
  const [llmFallbackProvider2, setLlmFallbackProvider2] = useState('');
  const [groupChatModel, setGroupChatModel] = useState('');
  const [groupChatProvider, setGroupChatProvider] = useState('');
  const [wakeModel, setWakeModel] = useState('');
  const [wakeProvider, setWakeProvider] = useState('');
  const [permissions, setPermissions] = useState<ChoomPermissions>({ ssh: false });

  // Image settings - now with two modes
  const [generalSettings, setGeneralSettings] = useState<ImageModeSettings>({ ...emptyModeSettings });
  const [selfPortraitSettings, setSelfPortraitSettings] = useState<ImageModeSettings & { characterPrompt?: string }>({ ...emptyModeSettings });

  // Current image tab
  const [imageTab, setImageTab] = useState<'general' | 'selfPortrait'>('general');
  // Her own image engine ('' = Settings'), over Settings > Image's.
  const [imageEngine, setImageEngine] = useState<'' | ImageEngine>('');
  const settingsEngine: ImageEngine = useAppStore((st) => st.settings.imageGen.engine) || 'forge';
  const effectiveEngine: ImageEngine = imageEngine || settingsEngine;

  // Dropdown options
  const [models, setModels] = useState<ModelOption[]>([]);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [checkpoints, setCheckpoints] = useState<CheckpointOption[]>([]);
  const [availableLoras, setAvailableLoras] = useState<LoraOption[]>([]);
  const [samplers, setSamplers] = useState<SamplerOption[]>([]);
  const [schedulers, setSchedulers] = useState<SchedulerOption[]>([]);
  const [modules, setModules] = useState<ModuleOption[]>([]);
  const [isLoadingOptions, setIsLoadingOptions] = useState(false);
  const [isSaving, setIsSaving] = useState(false);

  // Delete confirmation state
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [deleteConfirmName, setDeleteConfirmName] = useState('');
  const [isDeleting, setIsDeleting] = useState(false);

  // Reset delete state when choom changes or dialog closes
  useEffect(() => {
    setShowDeleteConfirm(false);
    setDeleteConfirmName('');
  }, [choom?.id, open]);

  // Load initial data when choom changes
  useEffect(() => {
    if (choom) {
      setName(choom.name || '');
      setDescription(choom.description || '');
      setSystemPrompt(choom.systemPrompt || '');
      setAvatarUrl(choom.avatarUrl || '');
      setCompanionId(choom.companionId || '');
      setVoiceId(choom.voiceId || '');
      setTtsProviderId(choom.ttsProviderId || '');
      setLlmModel(choom.llmModel || '');
      setLlmEndpoint(choom.llmEndpoint || '');
      setLlmProviderId(choom.llmProviderId || '');
      setLlmTimeoutSec(choom.llmTimeoutSec ? String(choom.llmTimeoutSec) : '');
      setLlmFallbackModel1(choom.llmFallbackModel1 || '');
      setLlmFallbackProvider1(choom.llmFallbackProvider1 || (choom.llmFallbackModel1 ? '_local' : ''));
      setLlmFallbackModel2(choom.llmFallbackModel2 || '');
      setLlmFallbackProvider2(choom.llmFallbackProvider2 || (choom.llmFallbackModel2 ? '_local' : ''));
      setGroupChatModel(choom.groupChatModel || '');
      setGroupChatProvider(choom.groupChatProvider || (choom.groupChatModel ? '_local' : ''));
      setWakeModel(choom.wakeModel || '');
      setWakeProvider(choom.wakeProvider || (choom.wakeModel ? '_local' : ''));
      setPermissions(normalizeChoomPermissions(choom.permissions));

      // Parse image settings
      const imgSettings = choom.imageSettings;
      setImageEngine(imgSettings?.engine === 'forge' || imgSettings?.engine === 'h3image' ? imgSettings.engine : '');
      if (imgSettings) {
        setGeneralSettings(imgSettings.general || { ...emptyModeSettings });
        setSelfPortraitSettings(imgSettings.selfPortrait || { ...emptyModeSettings });
      } else {
        setGeneralSettings({ ...emptyModeSettings });
        setSelfPortraitSettings({ ...emptyModeSettings });
      }
    }
  }, [choom]);

  // Fetch local models from the actual LM Studio endpoint.
  // Accepts an optional override so callers can pass the correct endpoint
  // immediately after a state change (React batches setState, so reading
  // `llmEndpoint` inside the same event handler would return the OLD value).
  // Track the endpoint the current `models` state belongs to, so stale responses from a previous
  // endpoint (e.g., Mac fetch resolving after the user switched to PC) can be discarded.
  const activeModelsEndpoint = useRef<string>('');

  // Live model lists for fallback pickers. Each refetches when its provider/endpoint changes.
  const fb1Local = llmFallbackProvider1 === '_local' ? (llmEndpoint || settings.llm.endpoint) : undefined;
  const fb2Local = llmFallbackProvider2 === '_local' ? (llmEndpoint || settings.llm.endpoint) : undefined;
  const groupLocal = groupChatProvider === '_local' ? (llmEndpoint || settings.llm.endpoint) : undefined;
  const fb1Live = useLiveModels({
    providerId: llmFallbackProvider1 && llmFallbackProvider1 !== '_none' && llmFallbackProvider1 !== '_local' ? llmFallbackProvider1 : undefined,
    providers: settings.providers || [],
    localEndpoint: fb1Local,
    enabled: open && !!llmFallbackProvider1 && llmFallbackProvider1 !== '_none',
  });
  const fb2Live = useLiveModels({
    providerId: llmFallbackProvider2 && llmFallbackProvider2 !== '_none' && llmFallbackProvider2 !== '_local' ? llmFallbackProvider2 : undefined,
    providers: settings.providers || [],
    localEndpoint: fb2Local,
    enabled: open && !!llmFallbackProvider2 && llmFallbackProvider2 !== '_none',
  });
  const groupLive = useLiveModels({
    providerId: groupChatProvider && groupChatProvider !== '_none' && groupChatProvider !== '_local' ? groupChatProvider : undefined,
    providers: settings.providers || [],
    localEndpoint: groupLocal,
    enabled: open && !!groupChatProvider && groupChatProvider !== '_none',
  });
  const wakeLocal = wakeProvider === '_local' ? (llmEndpoint || settings.llm.endpoint) : undefined;
  const wakeLive = useLiveModels({
    providerId: wakeProvider && wakeProvider !== '_none' && wakeProvider !== '_local' ? wakeProvider : undefined,
    providers: settings.providers || [],
    localEndpoint: wakeLocal,
    enabled: open && !!wakeProvider && wakeProvider !== '_none',
  });

  const fetchLocalModels = async (endpointOverride?: string, apiKeyOverride?: string) => {
    const ep = endpointOverride || llmEndpoint || settings.llm.endpoint;
    if (!ep) return;
    activeModelsEndpoint.current = ep;
    try {
      const res = await requestModelList(ep, apiKeyOverride);
      if (res.ok) {
        // If the user switched endpoints while this fetch was in flight, drop the result.
        if (activeModelsEndpoint.current !== ep) return;
        const data = await res.json();
        const seen = new Set<string>();
        setModels((data.models || []).filter((m: ModelOption) => {
          if (seen.has(m.id)) return false;
          seen.add(m.id);
          return true;
        }));
      }
    } catch (error) {
      console.error('Failed to fetch local models:', error);
    }
  };

  // Refetch models live whenever the user picks a different provider (or clears it back to local).
  useEffect(() => {
    if (!open) return;
    if (llmProviderId) {
      const provider = (settings.providers || []).find((p: LLMProviderConfig) => p.id === llmProviderId);
      if (provider?.endpoint) fetchLocalModels(provider.endpoint, provider.apiKey || undefined);
    } else if (llmEndpoint || settings.llm.endpoint) {
      fetchLocalModels(llmEndpoint || settings.llm.endpoint);
    }
  }, [llmProviderId, llmEndpoint, open]);

  // Fetch options from services
  const fetchOptions = async () => {
    setIsLoadingOptions(true);
    try {
      // List voices from the server this Choom actually speaks through — a
      // pinned server may host a different set than the global default.
      const choomTtsEndpoint =
        (ttsProviderId && (settings.ttsProviders || []).find((p) => p.id === ttsProviderId)?.endpoint)
        || settings.tts.endpoint;
      const ttsEndpointParam = encodeURIComponent(choomTtsEndpoint);
      const imageGenEndpointParam = encodeURIComponent(settings.imageGen.endpoint);

      // Note: model fetching is owned by the [llmProviderId, llmEndpoint, open] effect — it
      // knows the correct endpoint (provider-specific vs. local). Don't fetch here or it races.
      const [voicesRes, checkpointsRes] = await Promise.allSettled([
        fetch(`/api/services/voices?endpoint=${ttsEndpointParam}`),
        fetch(`/api/services/checkpoints?endpoint=${imageGenEndpointParam}`),
      ]);

      if (voicesRes.status === 'fulfilled' && voicesRes.value.ok) {
        const data = await voicesRes.value.json();
        setVoices(data.voices || []);
      }

      if (checkpointsRes.status === 'fulfilled' && checkpointsRes.value.ok) {
        const data = await checkpointsRes.value.json();
        setCheckpoints(data.checkpoints || []);
        setAvailableLoras(data.loras || []);
        setSamplers(data.samplers || []);
        setSchedulers(data.schedulers || []);
        setModules(data.modules || []);
      }
    } catch (error) {
      console.error('Failed to fetch options:', error);
    } finally {
      setIsLoadingOptions(false);
    }
  };

  useEffect(() => {
    if (open) {
      fetchOptions();
    }
    // ttsProviderId is a dependency: voices are per-server, so switching the
    // TTS server has to re-list them.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, ttsProviderId]);

  const handleSave = async () => {
    if (!choom) return;

    setIsSaving(true);
    try {
      // Clean up empty settings
      const cleanSettings = (s: ImageModeSettings) => {
        const result: ImageModeSettings = {};
        if (s.checkpoint) result.checkpoint = s.checkpoint;
        if (s.checkpointType) result.checkpointType = s.checkpointType;
        if (s.loras && s.loras.length > 0) result.loras = s.loras;
        if (s.negativePrompt) result.negativePrompt = s.negativePrompt;
        if (s.promptPrefix) result.promptPrefix = s.promptPrefix;
        if (s.promptSuffix) result.promptSuffix = s.promptSuffix;
        if (s.sampler) result.sampler = s.sampler;
        if (s.scheduler) result.scheduler = s.scheduler;
        if (s.steps !== undefined && s.steps !== null) result.steps = s.steps;
        if (s.cfgScale !== undefined && s.cfgScale !== null) result.cfgScale = s.cfgScale;
        if (s.distilledCfg !== undefined && s.distilledCfg !== null) result.distilledCfg = s.distilledCfg;
        if (s.width !== undefined && s.width !== null) result.width = s.width;
        if (s.height !== undefined && s.height !== null) result.height = s.height;
        if (s.size) result.size = s.size;
        if (s.aspect) result.aspect = s.aspect;
        if (s.upscale) result.upscale = s.upscale;
        if (s.hiresFix) result.hiresFix = s.hiresFix;
        if (s.hiresScale !== undefined && s.hiresScale !== null) result.hiresScale = s.hiresScale;
        if (s.hiresDenoise !== undefined && s.hiresDenoise !== null) result.hiresDenoise = s.hiresDenoise;
        if (s.hiresSteps !== undefined && s.hiresSteps !== null) result.hiresSteps = s.hiresSteps;
        // Legacy single toggle folds into the two new ones on save.
        const autonomy = { size: s.choomDecidesSize ?? s.choomDecides, aspect: s.choomDecidesAspect ?? s.choomDecides };
        if (autonomy.size) result.choomDecidesSize = true;
        if (autonomy.aspect) result.choomDecidesAspect = true;
        if (s.modules && s.modules.length > 0) result.modules = s.modules;
        if (s.referenceImages && s.referenceImages.length > 0) result.referenceImages = s.referenceImages;
        if (s.referenceMaxDim !== undefined && s.referenceMaxDim !== null) result.referenceMaxDim = s.referenceMaxDim;
        return Object.keys(result).length > 0 ? result : undefined;
      };

      const cleanedGeneral = cleanSettings(generalSettings);
      const cleanedSelfPortrait = cleanSettings(selfPortraitSettings);
      const selfPortraitWithCharacter = cleanedSelfPortrait
        ? { ...cleanedSelfPortrait, characterPrompt: selfPortraitSettings.characterPrompt || undefined }
        : selfPortraitSettings.characterPrompt
          ? { characterPrompt: selfPortraitSettings.characterPrompt }
          : undefined;

      // If avatar photo changed, clear the avatar service cache for this choom
      if (avatarUrl !== choom.avatarUrl) {
        fetch('/api/avatar/animate/clear-cache', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ choomId: choom.id }),
        }).catch(() => {});
      }

      await onSave({
        id: choom.id,
        name,
        description: description || null,
        systemPrompt,
        avatarUrl: avatarUrl || null,
        companionId: companionId || null,
        voiceId: voiceId || null,
        ttsProviderId: ttsProviderId || null,
        llmModel: llmModel || null,
        llmEndpoint: llmEndpoint || null,
        llmProviderId: llmProviderId || null,
        llmTimeoutSec: llmTimeoutSec ? parseInt(llmTimeoutSec, 10) : null,
        llmFallbackModel1: llmFallbackModel1 || null,
        llmFallbackProvider1: (llmFallbackProvider1 && llmFallbackProvider1 !== '_local') ? llmFallbackProvider1 : null,
        llmFallbackModel2: llmFallbackModel2 || null,
        llmFallbackProvider2: (llmFallbackProvider2 && llmFallbackProvider2 !== '_local') ? llmFallbackProvider2 : null,
        groupChatModel: groupChatModel || null,
        groupChatProvider: (groupChatProvider && groupChatProvider !== '_local') ? groupChatProvider : null,
        wakeModel: wakeModel || null,
        wakeProvider: (wakeProvider && wakeProvider !== '_local') ? wakeProvider : null,
        permissions,
        imageSettings: (cleanedGeneral || selfPortraitWithCharacter || imageEngine) ? {
          ...(imageEngine ? { engine: imageEngine } : {}),
          general: cleanedGeneral,
          selfPortrait: selfPortraitWithCharacter,
        } : null,
      });
      onOpenChange(false);
    } catch (error) {
      console.error('Failed to save choom:', error);
    } finally {
      setIsSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!choom || !onDelete || deleteConfirmName !== choom.name) return;
    setIsDeleting(true);
    try {
      await onDelete(choom.id);
      setShowDeleteConfirm(false);
      setDeleteConfirmName('');
      onOpenChange(false);
    } catch (error) {
      console.error('Failed to delete choom:', error);
    } finally {
      setIsDeleting(false);
    }
  };

  // Memoized callbacks for image settings updates
  const handleGeneralSettingsChange = useCallback((updates: Partial<ImageModeSettings & { characterPrompt?: string }>) => {
    setGeneralSettings(prev => ({ ...prev, ...updates }));
  }, []);

  const handleSelfPortraitSettingsChange = useCallback((updates: Partial<ImageModeSettings & { characterPrompt?: string }>) => {
    setSelfPortraitSettings(prev => ({ ...prev, ...updates }));
  }, []);

  if (!choom) return null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* On a phone the panel was taller than the screen and Save sat below its edge (Donny, Dec 13 2026: "I was
          able to see the save button but just a little bit"). Its contents were wider than the phone: a grid
          column grows to its widest child (the row of five tabs), and the scroll area lays its content out as a
          table, which also grows. So the one column is held to the panel width (minmax(0,1fr)), the scroll
          content is a plain block, the tab row scrolls sideways and the footer wraps. The scroll area was also
          a fixed 55vh; it now takes what the visible screen (dvh) leaves after the header, tabs and footer. */}
      <DialogContent className="max-w-2xl max-h-[96dvh] p-0 max-sm:gap-2 grid-cols-[minmax(0,1fr)] overflow-hidden">
        <DialogHeader className="p-6 pb-0 max-sm:p-4 max-sm:pb-0">
          <DialogTitle className="flex items-center justify-between max-sm:pr-6">
            <span>Edit Choom: {choom.name}</span>
            <Button
              variant="ghost"
              size="sm"
              onClick={fetchOptions}
              disabled={isLoadingOptions}
              className="h-8"
            >
              <RefreshCw className={cn('h-4 w-4', isLoadingOptions && 'animate-spin')} />
              <span className="ml-2 text-xs">Refresh</span>
            </Button>
          </DialogTitle>
          <DialogDescription>
            Configure personality, voice, model, image generation, and access permissions.
          </DialogDescription>
        </DialogHeader>

        <Tabs defaultValue="basic" className="w-full min-w-0">
          <TabsList className="w-full justify-start px-6 max-sm:px-2 bg-transparent border-b rounded-none overflow-x-auto overflow-y-hidden">
            <TabsTrigger value="basic">Basic</TabsTrigger>
            <TabsTrigger value="prompt">Prompt</TabsTrigger>
            <TabsTrigger value="permissions">Permissions</TabsTrigger>
            <TabsTrigger value="voice-model">Voice/Model</TabsTrigger>
            <TabsTrigger value="image">Images</TabsTrigger>
          </TabsList>

          <ScrollArea className="h-[min(55vh,calc(100dvh-19rem))] [&>[data-radix-scroll-area-viewport]>div]:!block">
            <div className="p-6 max-sm:p-4">
              {/* Basic Info Tab */}
              <TabsContent value="basic" className="mt-0 space-y-4">
                <div className="space-y-2">
                  <label className="text-sm font-medium">Name</label>
                  <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Enter name" />
                </div>
                <div className="space-y-2">
                  <label className="text-sm font-medium">Description</label>
                  <Textarea value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Describe this Choom..." rows={3} />
                </div>
                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <label className="text-sm font-medium">Avatar</label>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <Info className="h-3.5 w-3.5 text-muted-foreground cursor-help" />
                      </TooltipTrigger>
                      <TooltipContent>
                        <p className="max-w-xs">Enter a URL, browse for a file, or drag and drop an image. The image will be stored in the app. Recommended: PNG or JPG, 256x256 pixels or larger.</p>
                      </TooltipContent>
                    </Tooltip>
                  </div>
                  <div className="flex gap-2">
                    <Input
                      value={avatarUrl}
                      onChange={(e) => setAvatarUrl(e.target.value)}
                      placeholder="URL or drop image here"
                      className="flex-1"
                    />
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      id="avatar-file-input"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) {
                          const reader = new FileReader();
                          reader.onload = (ev) => {
                            if (ev.target?.result) {
                              setAvatarUrl(ev.target.result as string);
                            }
                          };
                          reader.readAsDataURL(file);
                        }
                      }}
                    />
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => document.getElementById('avatar-file-input')?.click()}
                    >
                      Browse
                    </Button>
                  </div>
                  <div
                    className={cn(
                      "mt-2 border-2 border-dashed rounded-lg p-4 text-center transition-colors",
                      "hover:border-primary/50 cursor-pointer",
                      avatarUrl ? "border-transparent" : "border-border"
                    )}
                    onDragOver={(e) => { e.preventDefault(); e.currentTarget.classList.add('border-primary'); }}
                    onDragLeave={(e) => { e.currentTarget.classList.remove('border-primary'); }}
                    onDrop={(e) => {
                      e.preventDefault();
                      e.currentTarget.classList.remove('border-primary');
                      const file = e.dataTransfer.files[0];
                      if (file && file.type.startsWith('image/')) {
                        const reader = new FileReader();
                        reader.onload = (ev) => {
                          if (ev.target?.result) {
                            setAvatarUrl(ev.target.result as string);
                          }
                        };
                        reader.readAsDataURL(file);
                      }
                    }}
                    onClick={() => !avatarUrl && document.getElementById('avatar-file-input')?.click()}
                  >
                    {avatarUrl ? (
                      <div className="relative w-20 h-20 mx-auto rounded-lg overflow-hidden bg-muted">
                        <NextImage src={avatarUrl} alt="Avatar" width={80} height={80} unoptimized className="w-full h-full object-cover" onError={(e) => { (e.target as HTMLImageElement).style.display = 'none'; }} />
                        <Button
                          type="button"
                          variant="destructive"
                          size="sm"
                          className="absolute -top-1 -right-1 h-6 w-6 p-0 rounded-full"
                          onClick={(e) => { e.stopPropagation(); setAvatarUrl(''); }}
                        >
                          <X className="h-3 w-3" />
                        </Button>
                      </div>
                    ) : (
                      <p className="text-xs text-muted-foreground">Drop image here or click to browse</p>
                    )}
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <label className="text-sm font-medium">Memory ID</label>
                    <Tooltip>
                      <TooltipTrigger asChild><Info className="h-3.5 w-3.5 text-muted-foreground cursor-help" /></TooltipTrigger>
                      <TooltipContent><p>Custom ID for this Choom&apos;s memories</p></TooltipContent>
                    </Tooltip>
                  </div>
                  <Input value={companionId} onChange={(e) => setCompanionId(e.target.value)} placeholder="Leave empty to use Choom ID" className="font-mono text-sm" />
                  <p className="text-xs text-muted-foreground">Current: {companionId || choom?.id || 'Not set'}</p>
                </div>
              </TabsContent>

              {/* Capability Permissions Tab */}
              <TabsContent value="permissions" className="mt-0 space-y-4">
                <div className="rounded-lg border p-4">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-1.5">
                      <h4 className="text-sm font-medium">Remote SSH</h4>
                      <p className="text-xs text-muted-foreground">
                        Allow this Choom to run non-interactive commands on computers reachable from this machine through SSH.
                      </p>
                    </div>
                    <Switch
                      checked={permissions.ssh}
                      onCheckedChange={(ssh) => setPermissions({ ssh })}
                      aria-label="Allow remote SSH"
                    />
                  </div>
                  <p className="mt-3 rounded-md bg-muted/50 p-3 text-xs text-muted-foreground">
                    Uses this machine&apos;s existing OpenSSH keys and known hosts. Enable only for work that needs remote access; SSH passwords and host-key prompts cannot be handled by a Choom.
                  </p>
                </div>
              </TabsContent>

              {/* System Prompt Tab */}
              <TabsContent value="prompt" className="mt-0 space-y-4">
                <div className="space-y-2">
                  <label className="text-sm font-medium">System Prompt</label>
                  <Textarea value={systemPrompt} onChange={(e) => setSystemPrompt(e.target.value)} placeholder="You are a helpful AI assistant..." rows={20} className="font-mono text-sm" />
                  <p className="text-xs text-muted-foreground">{systemPrompt.length} characters</p>
                </div>
              </TabsContent>

              {/* Voice & Model Tab */}
              <TabsContent value="voice-model" className="mt-0 space-y-6">
                <div className="space-y-4">
                  <h4 className="text-sm font-medium">TTS Server</h4>
                  <Select
                    value={ttsProviderId || '_default'}
                    onValueChange={(v) => {
                      // Voices are per-server; clear so the list cannot show the
                      // previous server's options while the refetch is in flight.
                      setVoices([]);
                      setTtsProviderId(v === '_default' ? '' : v);
                    }}
                  >
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="_default">Default ({settings.tts.endpoint})</SelectItem>
                      {(settings.ttsProviders || []).map((p) => (
                        <SelectItem key={p.id} value={p.id}>
                          {p.name}
                          <span className="ml-2 text-xs text-muted-foreground">{p.endpoint}</span>
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <p className="text-xs text-muted-foreground">
                    Pin this Choom to its own TTS server — useful for trying a new engine on
                    one Choom, or spreading load. Switching voices on one server is free, so
                    this is about which engine speaks, not turn-taking speed.
                  </p>
                </div>
                <Separator />
                <div>
                  <h4 className="text-sm font-medium mb-4">Voice</h4>
                  {voices.length > 0 ? (
                    <Select value={voiceId || '__default__'} onValueChange={(v) => setVoiceId(v === '__default__' ? '' : v)}>
                      <SelectTrigger><SelectValue placeholder="Use default voice" /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="__default__">Use default voice</SelectItem>
                        {voices.map((voice) => <SelectItem key={voice.id} value={voice.id}>{voice.name}</SelectItem>)}
                      </SelectContent>
                    </Select>
                  ) : (
                    <Input value={voiceId} onChange={(e) => setVoiceId(e.target.value)} placeholder="Leave empty to use default" />
                  )}
                </div>
                <Separator />
                <div className="space-y-4">
                  <h4 className="text-sm font-medium">LLM Provider</h4>
                  <Select
                    value={llmProviderId || '_local'}
                    onValueChange={(v) => {
                      // Clear models immediately so the dropdown doesn't flash the previous provider's
                      // list while the new fetch is in flight. The [llmProviderId, ...] effect will repopulate.
                      setModels([]);
                      if (v === '_local') {
                        setLlmProviderId('');
                        setLlmEndpoint('');
                        setLlmModel('');
                      } else {
                        const provider = (settings.providers || []).find((p: LLMProviderConfig) => p.id === v);
                        setLlmProviderId(v);
                        setLlmEndpoint(provider?.endpoint || '');
                        setLlmModel(provider?.models?.[0] || '');
                      }
                    }}
                  >
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="_local">Local (LM Studio / Ollama)</SelectItem>
                      {(settings.providers || []).map((p: LLMProviderConfig) => (
                        <SelectItem key={p.id} value={p.id}>
                          {p.name}
                          <span className="ml-2 text-xs text-muted-foreground">({p.type})</span>
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>

                  <div className="space-y-2">
                    <label className="text-sm font-medium">Model</label>
                    {(() => {
                      const selectedProvider = (settings.providers || []).find((p: LLMProviderConfig) => p.id === llmProviderId);
                      // For provider-backed Chooms, prefer live-fetched models; fall back to persisted cache.
                      if (selectedProvider) {
                        const liveOptions: ModelOption[] = models.length > 0
                          ? models
                          : (selectedProvider.models || []).map((m: string) => ({ id: m, name: m }));
                        if (liveOptions.length > 0) {
                          // If the saved model isn't in the live list, don't let <SelectValue/> display it
                          // as the selected text — clear the value so the placeholder surfaces the warning.
                          const stale = !!llmModel && !liveOptions.some((m) => m.id === llmModel);
                          // "Default" is what the server runs when her model is blank: the first
                          // model in this provider's saved list (app/api/chat/route.ts, Layer 3b),
                          // not the first of the live list. They differed (Dec 28 2026): the menu
                          // said Default (claude-sonnet-5-6) and she ran on claude-opus-5. Picking
                          // it saves that model by name, so she stays on it if the list changes.
                          const serverDefault = selectedProvider.models?.[0] || liveOptions[0].id;
                          return (
                            <Select
                              value={stale ? '' : (llmModel || '_default')}
                              onValueChange={(v) => { if (v) setLlmModel(v === '_default' ? serverDefault : v); }}
                            >
                              <SelectTrigger>
                                <SelectValue placeholder={stale ? `⚠ Saved: ${llmModel} (not available — pick one)` : 'Select model'} />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value="_default">Default ({serverDefault})</SelectItem>
                                {liveOptions.map((m) => (
                                  <SelectItem key={m.id} value={m.id}>
                                    <span className="flex items-center gap-2">
                                      {m.loaded && <span className="inline-block h-2 w-2 rounded-full bg-green-500" title="Loaded in LM Studio" />}
                                      {m.name}
                                    </span>
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                          );
                        }
                      }
                      // Local models dropdown or text input
                      if (models.length > 0) {
                        const stale = !!llmModel && !models.some((m) => m.id === llmModel);
                        return (
                          <Select
                            value={stale ? '' : (llmModel || '__default__')}
                            onValueChange={(v) => setLlmModel(v === '__default__' ? '' : v)}
                          >
                            <SelectTrigger>
                              <SelectValue placeholder={stale ? `⚠ Saved: ${llmModel} (not available — pick one)` : 'Use default model'} />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value="__default__">Use default model</SelectItem>
                              {models.map((model) => (
                                <SelectItem key={model.id} value={model.id}>
                                  <span className="flex items-center gap-2">
                                    {model.loaded && <span className="inline-block h-2 w-2 rounded-full bg-green-500" title="Loaded in LM Studio" />}
                                    {model.name}
                                  </span>
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        );
                      }
                      return <Input value={llmModel} onChange={(e) => setLlmModel(e.target.value)} placeholder="Leave empty to use default" />;
                    })()}
                    {/* Warn when the saved model isn't in the current list (covers both local and provider paths). */}
                    {llmModel && (() => {
                      const liveIds = models.length > 0
                        ? models.map((m) => m.id)
                        : (llmProviderId ? ((settings.providers || []).find((p: LLMProviderConfig) => p.id === llmProviderId)?.models || []) : []);
                      if (liveIds.length === 0 || liveIds.includes(llmModel)) return null;
                      return (
                        <p className="text-xs text-amber-600 dark:text-amber-500">
                          ⚠ Saved model <code className="font-mono">{llmModel}</code> is not in this endpoint&apos;s current list. Pick a model above to fix.
                        </p>
                      );
                    })()}
                  </div>

                  {/* Show endpoint (read-only for providers, editable for local) */}
                  {llmProviderId ? (
                    <div className="space-y-2">
                      <label className="text-sm font-medium">Endpoint</label>
                      <Input value={llmEndpoint} disabled className="text-sm text-muted-foreground" />
                      <p className="text-xs text-muted-foreground">Set by provider — edit in Settings &gt; Providers</p>
                    </div>
                  ) : (
                    <div className="space-y-2">
                      <label className="text-sm font-medium">Endpoint Override</label>
                      <Input value={llmEndpoint} onChange={(e) => setLlmEndpoint(e.target.value)} placeholder="Leave empty to use default" />
                    </div>
                  )}

                  {/* LLM Response Timeout */}
                  <div className="space-y-2">
                    <label className="text-sm font-medium">Response Timeout (seconds)</label>
                    <Input
                      type="number"
                      value={llmTimeoutSec}
                      onChange={(e) => setLlmTimeoutSec(e.target.value)}
                      placeholder="180"
                      min="30"
                      max="600"
                    />
                    <p className="text-xs text-muted-foreground">
                      Wall-clock timeout per iteration (default: 180s).
                      Between-token timeout = 75% of this ({Math.max(120, Math.floor((parseInt(llmTimeoutSec) || 180) * 0.75))}s) — how long silence is tolerated mid-stream.
                    </p>
                  </div>

                  <Separator />

                  {/* Fallback Models */}
                  <div className="space-y-4">
                    <div>
                      <h4 className="text-sm font-medium">Fallback Models</h4>
                      <p className="text-xs text-muted-foreground mt-1">If the primary model times out or is unavailable, these models will be tried in order.</p>
                    </div>

                    {/* Fallback 1 */}
                    <div className="space-y-3 rounded-md border p-3">
                      <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Fallback 1</label>
                      <Select
                        value={llmFallbackProvider1 || '_none'}
                        onValueChange={(v) => {
                          if (v === '_none') {
                            setLlmFallbackProvider1('');
                            setLlmFallbackModel1('');
                          } else if (v === '_local') {
                            setLlmFallbackProvider1('_local');
                            setLlmFallbackModel1('');
                          } else {
                            const provider = (settings.providers || []).find((p: LLMProviderConfig) => p.id === v);
                            setLlmFallbackProvider1(v);
                            setLlmFallbackModel1(provider?.models?.[0] || '');
                          }
                        }}
                      >
                        <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                        <SelectContent>
                          <SelectItem value="_none">None (disabled)</SelectItem>
                          <SelectItem value="_local">Local (LM Studio / Ollama)</SelectItem>
                          {(settings.providers || []).map((p: LLMProviderConfig) => (
                            <SelectItem key={p.id} value={p.id}>
                              {p.name}
                              <span className="ml-2 text-xs text-muted-foreground">({p.type})</span>
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {llmFallbackProvider1 && llmFallbackProvider1 !== '_none' && (() => {
                        const options = fb1Live.models;
                        if (options.length === 0) {
                          return <Input value={llmFallbackModel1} onChange={(e) => setLlmFallbackModel1(e.target.value)} placeholder="Model name (leave empty = none)" className="h-8 text-xs" />;
                        }
                        const stale = !!llmFallbackModel1 && !options.some((m) => m.id === llmFallbackModel1);
                        const defaultSentinel = llmFallbackProvider1 === '_local' ? '__default__' : '_default';
                        const defaultLabel = llmFallbackProvider1 === '_local' ? 'Same as primary' : `Default (${options[0].name})`;
                        return (
                          <Select
                            value={stale ? '' : (llmFallbackModel1 || defaultSentinel)}
                            onValueChange={(v) => setLlmFallbackModel1(v === defaultSentinel ? '' : v)}
                          >
                            <SelectTrigger className="h-8 text-xs">
                              <SelectValue placeholder={stale ? `⚠ Saved: ${llmFallbackModel1} (not available)` : 'Select model'} />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value={defaultSentinel}>{defaultLabel}</SelectItem>
                              {options.map((m) => (
                                <SelectItem key={m.id} value={m.id}>
                                  <span className="flex items-center gap-2">
                                    {m.loaded && <span className="inline-block h-2 w-2 rounded-full bg-green-500" title="Loaded in LM Studio" />}
                                    {m.name}
                                  </span>
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        );
                      })()}
                    </div>

                    {/* Fallback 2 */}
                    <div className="space-y-3 rounded-md border p-3">
                      <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">Fallback 2</label>
                      <Select
                        value={llmFallbackProvider2 || '_none'}
                        onValueChange={(v) => {
                          if (v === '_none') {
                            setLlmFallbackProvider2('');
                            setLlmFallbackModel2('');
                          } else if (v === '_local') {
                            setLlmFallbackProvider2('_local');
                            setLlmFallbackModel2('');
                          } else {
                            const provider = (settings.providers || []).find((p: LLMProviderConfig) => p.id === v);
                            setLlmFallbackProvider2(v);
                            setLlmFallbackModel2(provider?.models?.[0] || '');
                          }
                        }}
                      >
                        <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                        <SelectContent>
                          <SelectItem value="_none">None (disabled)</SelectItem>
                          <SelectItem value="_local">Local (LM Studio / Ollama)</SelectItem>
                          {(settings.providers || []).map((p: LLMProviderConfig) => (
                            <SelectItem key={p.id} value={p.id}>
                              {p.name}
                              <span className="ml-2 text-xs text-muted-foreground">({p.type})</span>
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {llmFallbackProvider2 && llmFallbackProvider2 !== '_none' && (() => {
                        const options = fb2Live.models;
                        if (options.length === 0) {
                          return <Input value={llmFallbackModel2} onChange={(e) => setLlmFallbackModel2(e.target.value)} placeholder="Model name (leave empty = none)" className="h-8 text-xs" />;
                        }
                        const stale = !!llmFallbackModel2 && !options.some((m) => m.id === llmFallbackModel2);
                        const defaultSentinel = llmFallbackProvider2 === '_local' ? '__default__' : '_default';
                        const defaultLabel = llmFallbackProvider2 === '_local' ? 'Same as primary' : `Default (${options[0].name})`;
                        return (
                          <Select
                            value={stale ? '' : (llmFallbackModel2 || defaultSentinel)}
                            onValueChange={(v) => setLlmFallbackModel2(v === defaultSentinel ? '' : v)}
                          >
                            <SelectTrigger className="h-8 text-xs">
                              <SelectValue placeholder={stale ? `⚠ Saved: ${llmFallbackModel2} (not available)` : 'Select model'} />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value={defaultSentinel}>{defaultLabel}</SelectItem>
                              {options.map((m) => (
                                <SelectItem key={m.id} value={m.id}>
                                  <span className="flex items-center gap-2">
                                    {m.loaded && <span className="inline-block h-2 w-2 rounded-full bg-green-500" title="Loaded in LM Studio" />}
                                    {m.name}
                                  </span>
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        );
                      })()}
                    </div>
                  </div>

                  <Separator />

                  {/* Group Chat Model — used when this Choom is INVITED into a room she did NOT create */}
                  <div className="space-y-3">
                    <div>
                      <h4 className="text-sm font-medium">Group Chat Model</h4>
                      <p className="text-xs text-muted-foreground mt-1">
                        Model used when this Choom is <span className="font-medium">invited</span> into a group room she didn&apos;t create. If it fails, her primary model and then her fallback models are tried, in that order. Leave as &ldquo;Use primary model&rdquo; to keep her normal model in group rooms. (The room creator&apos;s seat uses the room-creator model from LLM settings instead.)
                      </p>
                    </div>
                    <div className="space-y-3 rounded-md border p-3">
                      <Select
                        value={groupChatProvider || '_none'}
                        onValueChange={(v) => {
                          if (v === '_none') {
                            setGroupChatProvider('');
                            setGroupChatModel('');
                          } else if (v === '_local') {
                            setGroupChatProvider('_local');
                            setGroupChatModel('');
                          } else {
                            const provider = (settings.providers || []).find((p: LLMProviderConfig) => p.id === v);
                            setGroupChatProvider(v);
                            setGroupChatModel(provider?.models?.[0] || '');
                          }
                        }}
                      >
                        <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                        <SelectContent>
                          <SelectItem value="_none">Use primary model (no override)</SelectItem>
                          <SelectItem value="_local">Local (LM Studio / Ollama)</SelectItem>
                          {(settings.providers || []).map((p: LLMProviderConfig) => (
                            <SelectItem key={p.id} value={p.id}>
                              {p.name}
                              <span className="ml-2 text-xs text-muted-foreground">({p.type})</span>
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {groupChatProvider && groupChatProvider !== '_none' && (() => {
                        const options = groupLive.models;
                        if (options.length === 0) {
                          return <Input value={groupChatModel} onChange={(e) => setGroupChatModel(e.target.value)} placeholder="Model name (leave empty = none)" className="h-8 text-xs" />;
                        }
                        const stale = !!groupChatModel && !options.some((m) => m.id === groupChatModel);
                        const defaultSentinel = groupChatProvider === '_local' ? '__default__' : '_default';
                        const defaultLabel = groupChatProvider === '_local' ? 'Same as primary' : `Default (${options[0].name})`;
                        return (
                          <Select
                            value={stale ? '' : (groupChatModel || defaultSentinel)}
                            onValueChange={(v) => setGroupChatModel(v === defaultSentinel ? '' : v)}
                          >
                            <SelectTrigger className="h-8 text-xs">
                              <SelectValue placeholder={stale ? `⚠ Saved: ${groupChatModel} (not available)` : 'Select model'} />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value={defaultSentinel}>{defaultLabel}</SelectItem>
                              {options.map((m) => (
                                <SelectItem key={m.id} value={m.id}>
                                  <span className="flex items-center gap-2">
                                    {m.loaded && <span className="inline-block h-2 w-2 rounded-full bg-green-500" title="Loaded in LM Studio" />}
                                    {m.name}
                                  </span>
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        );
                      })()}
                    </div>
                  </div>

                  <Separator />

                  {/* Wake-up Model — her own wake-ups (self-followups, heartbeat tasks); lib/wake-model.ts */}
                  <div className="space-y-3">
                    <div>
                      <h4 className="text-sm font-medium">Wake-up Model</h4>
                      <p className="text-xs text-muted-foreground mt-1">
                        Model for her own wake-ups: the follow-ups she books for herself and any heartbeat tasks. Chats with you stay on her primary model. If it fails, her primary model and then her fallback models are tried, in that order. A heartbeat task&apos;s own model (Settings &rarr; Heartbeats) still wins. Leave as &ldquo;Use primary model&rdquo; to wake on her normal model.
                      </p>
                    </div>
                    <div className="space-y-3 rounded-md border p-3">
                      <Select
                        value={wakeProvider || '_none'}
                        onValueChange={(v) => {
                          if (v === '_none') {
                            setWakeProvider('');
                            setWakeModel('');
                          } else if (v === '_local') {
                            setWakeProvider('_local');
                            setWakeModel('');
                          } else {
                            const provider = (settings.providers || []).find((p: LLMProviderConfig) => p.id === v);
                            setWakeProvider(v);
                            setWakeModel(provider?.models?.[0] || '');
                          }
                        }}
                      >
                        <SelectTrigger className="h-8 text-xs"><SelectValue /></SelectTrigger>
                        <SelectContent>
                          <SelectItem value="_none">Use primary model (no override)</SelectItem>
                          <SelectItem value="_local">Local (LM Studio / Ollama)</SelectItem>
                          {(settings.providers || []).map((p: LLMProviderConfig) => (
                            <SelectItem key={p.id} value={p.id}>
                              {p.name}
                              <span className="ml-2 text-xs text-muted-foreground">({p.type})</span>
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {wakeProvider && wakeProvider !== '_none' && (() => {
                        const options = wakeLive.models;
                        if (options.length === 0) {
                          return <Input value={wakeModel} onChange={(e) => setWakeModel(e.target.value)} placeholder="Model name (leave empty = none)" className="h-8 text-xs" />;
                        }
                        const stale = !!wakeModel && !options.some((m) => m.id === wakeModel);
                        const defaultSentinel = wakeProvider === '_local' ? '__default__' : '_default';
                        const defaultLabel = wakeProvider === '_local' ? 'Same as primary' : `Default (${options[0].name})`;
                        return (
                          <Select
                            value={stale ? '' : (wakeModel || defaultSentinel)}
                            onValueChange={(v) => setWakeModel(v === defaultSentinel ? '' : v)}
                          >
                            <SelectTrigger className="h-8 text-xs">
                              <SelectValue placeholder={stale ? `⚠ Saved: ${wakeModel} (not available)` : 'Select model'} />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value={defaultSentinel}>{defaultLabel}</SelectItem>
                              {options.map((m) => (
                                <SelectItem key={m.id} value={m.id}>
                                  <span className="flex items-center gap-2">
                                    {m.loaded && <span className="inline-block h-2 w-2 rounded-full bg-green-500" title="Loaded in LM Studio" />}
                                    {m.name}
                                  </span>
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        );
                      })()}
                    </div>
                  </div>
                </div>
              </TabsContent>

              {/* Image Settings Tab - with sub-tabs for General and Self-Portrait */}
              <TabsContent value="image" className="mt-0">
                {/* Her image engine: Settings' unless she has her own */}
                <div className="space-y-2 mb-4">
                  <label className="text-sm font-medium">Image engine</label>
                  <Select value={imageEngine || '__settings__'} onValueChange={(v) => setImageEngine(v === '__settings__' ? '' : (v as ImageEngine))}>
                    <SelectTrigger className="hover:border-primary/50 transition-colors">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="__settings__">Same as Settings ({settingsEngine === 'h3image' ? 'MiniMax H3 Image' : 'Forge: Flux.2 Klein'})</SelectItem>
                      <SelectItem value="forge">Forge: Flux.2 Klein</SelectItem>
                      <SelectItem value="h3image">MiniMax H3 Image</SelectItem>
                    </SelectContent>
                  </Select>
                  {effectiveEngine === 'h3image' && (
                    <p className="text-xs text-muted-foreground">
                      Her pictures come from MiniMax H3 Image, which has one fixed recipe. Below, the checkpoint, modules,
                      LoRAs, negative prompt, sampler, scheduler, steps, CFG and hires-fix are Klein's: dimmed, kept for when
                      she's on Klein. Her description, prompt prefix and suffix, reference pictures, size and aspect apply to both.
                    </p>
                  )}
                </div>
                <Tabs value={imageTab} onValueChange={(v) => setImageTab(v as 'general' | 'selfPortrait')}>
                  <TabsList className="w-full mb-4">
                    <TabsTrigger value="general" className="flex-1">General Images</TabsTrigger>
                    <TabsTrigger value="selfPortrait" className="flex-1">Self-Portraits</TabsTrigger>
                  </TabsList>

                  <TabsContent value="general" className="mt-0">
                    <p className="text-xs text-muted-foreground mb-4">
                      Settings for general image generation (landscapes, objects, etc.)
                    </p>
                    <ImageModeSettingsEditor
                      kleinOff={effectiveEngine === 'h3image'}
                      mode="general"
                      choomId={choom.id}
                      settings={generalSettings}
                      onSettingsChange={handleGeneralSettingsChange}
                      checkpoints={checkpoints}
                      availableLoras={availableLoras}
                      samplers={samplers}
                      schedulers={schedulers}
                      modules={modules}
                    />
                  </TabsContent>

                  <TabsContent value="selfPortrait" className="mt-0">
                    <p className="text-xs text-muted-foreground mb-4">
                      Settings for self-portrait generation (images of this Choom)
                    </p>
                    <ImageModeSettingsEditor
                      kleinOff={effectiveEngine === 'h3image'}
                      mode="selfPortrait"
                      choomId={choom.id}
                      settings={selfPortraitSettings}
                      onSettingsChange={handleSelfPortraitSettingsChange}
                      checkpoints={checkpoints}
                      availableLoras={availableLoras}
                      samplers={samplers}
                      schedulers={schedulers}
                      modules={modules}
                    />
                  </TabsContent>
                </Tabs>
              </TabsContent>
            </div>
          </ScrollArea>
        </Tabs>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 p-4 max-sm:p-3 border-t">
          <div>
            {onDelete && !showDeleteConfirm && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setShowDeleteConfirm(true)}
                className="text-red-400 hover:text-red-300 hover:bg-red-950/30"
              >
                <Trash2 className="h-4 w-4 mr-2" />
                Delete Choom
              </Button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" onClick={() => { setShowDeleteConfirm(false); setDeleteConfirmName(''); onOpenChange(false); }}>
              <X className="h-4 w-4 mr-2" />
              Cancel
            </Button>
            <Button onClick={handleSave} disabled={isSaving}>
              <Save className="h-4 w-4 mr-2" />
              {isSaving ? 'Saving...' : 'Save'}
            </Button>
          </div>
        </div>

        {/* Delete confirmation */}
        {showDeleteConfirm && (
          <div className="border-t border-red-900/50 bg-red-950/20 p-4 space-y-3">
            <div className="flex items-start gap-2">
              <AlertCircle className="h-5 w-5 text-red-400 flex-shrink-0 mt-0.5" />
              <div className="space-y-1">
                <p className="text-sm font-medium text-red-400">
                  Permanently delete {choom.name}?
                </p>
                <p className="text-xs text-muted-foreground">
                  This will remove all chats, messages, images, activity logs, notifications, habit entries, token usage records, and heartbeat schedules for this Choom. This cannot be undone.
                </p>
              </div>
            </div>
            <div className="space-y-2">
              <label className="text-xs text-muted-foreground">
                Type <span className="font-mono font-bold text-red-400">{choom.name}</span> to confirm:
              </label>
              <Input
                value={deleteConfirmName}
                onChange={(e) => setDeleteConfirmName(e.target.value)}
                placeholder={choom.name}
                className="h-8 text-sm border-red-900/50 focus:border-red-500"
                autoComplete="off"
              />
            </div>
            <div className="flex items-center gap-2">
              <Button
                variant="destructive"
                size="sm"
                onClick={handleDelete}
                disabled={deleteConfirmName !== choom.name || isDeleting}
              >
                <Trash2 className="h-4 w-4 mr-2" />
                {isDeleting ? 'Deleting...' : 'Delete permanently'}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => { setShowDeleteConfirm(false); setDeleteConfirmName(''); }}
              >
                Nevermind
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

