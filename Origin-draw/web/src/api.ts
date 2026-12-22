export interface Defaults {
  data_dir: string;
  output: string;
  preview_dir: string;
  xye_axis: string;
  xye_layout: string;
}

export type ScanRow = {
  source_key: string;
  detected_label: string;
  file_count: number;
  data_kinds: string[];
  files: {path: string; kind: string}[];
};

export interface ScanResponse {
  data_dir: string;
  suggested_output: string;
  rows: ScanRow[];
}

export interface LabelIssue {
  source_key: string;
  message: string;
}

export interface LabelWarning {
  label: string;
  source_keys: string[];
  message: string;
}

export interface Validation {
  valid: boolean;
  errors: LabelIssue[];
  warnings: LabelWarning[];
}

export type JobStatus = 'running' | 'success' | 'error';
export type JobAction = 'preview' | 'export' | 'verify';

export interface JobInfo {
  job_id: string;
  action: JobAction;
  status: JobStatus;
  message: string;
  details: string;
  output: string | null;
  elapsed: number;
  pptx: string | null;
  opju_saved: boolean;
}

export interface JobSnapshot {
  busy: boolean;
  job: JobInfo | null;
  progress: {done: number; total: number} | null;
  logs: string[];
  next: number;
}

export interface PreviewItem {
  id: string;
  title: string;
  group: string;
  version: number;
}

export interface VerifyRow {
  id: string;
  title: string;
  matches: boolean;
  differing_pixels: number;
  max_channel_difference: number;
  has_diff: boolean;
}

export interface Results {
  previews: PreviewItem[];
  verify: VerifyRow[];
}

export interface StateResponse extends JobSnapshot {
  defaults: Defaults;
}

export type Range = [number, number, number];
export interface AxisRanges {
  x?: Range;
  y?: Range;
}
export type PlotRanges = Record<string, AxisRanges>;

export interface JobRequest {
  action: JobAction;
  data_dir: string;
  output: string;
  preview_dir: string;
  xye_axis: string;
  xye_layout: string;
  labels: Record<string, string>;
  plot_ranges: PlotRanges;
  selected_files: string[];
  compose: boolean;
  powerpoint: boolean;
}

export type SeriesRole = 'line' | 'obs' | 'calc' | 'diff';

export interface SeriesSpec {
  sample_key: string;
  suffix: string;
  role: SeriesRole;
  color: string;
  x: number[];
  y: number[];
}

export interface GraphSpec {
  id: string;
  title: string;
  group: string;
  kind: string;
  x_title: string;
  y_title: string;
  x_range: Range;
  y_range: Range;
  legend_corner: 'top-right' | 'bottom-left';
  zoom_of: string | null;
  series: SeriesSpec[];
}

export interface StyleSpec {
  page: {width: number; height: number};
  plot_area: {left: number; top: number; right: number; bottom: number};
  units_per_pt: number;
  font_family: string;
  font_pt: {title: number; tick: number; legend: number};
  axis_thickness_pt: number;
  line_width_pt: {line: number; calc: number; diff: number};
  symbol_size_pt: number;
  legend: {
    line_sample_width: number;
    char_width: number;
    row_height: number;
    margin_right: number;
    margin_top: number;
    margin_left: number;
    margin_bottom: number;
  };
}

export interface PlotsResponse {
  style: StyleSpec;
  graphs: GraphSpec[];
  panels: number;
  slides: number;
  objects: number;
}

export class ApiError extends Error {
  readonly status: number;
  readonly extra: Record<string, unknown>;

  constructor(message: string, status: number, extra: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.extra = extra;
  }
}

const token = new URLSearchParams(window.location.search).get('t') ?? '';

async function call<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: {'X-Token': token, ...(body === undefined ? {} : {'Content-Type': 'application/json'})},
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError('Local service disconnected.Close this window, Restart“RunOrigin.cmd”.', 0, {});
  }
  const data = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) {
    throw new ApiError(String(data.error ?? `Request failed (${response.status})`), response.status, data);
  }
  return data as T;
}

export const api = {
  state: () => call<StateResponse>('/api/state'),
  scan: (data_dir: string) => call<ScanResponse>('/api/scan', {data_dir}),
  validate: (labels: Record<string, string>, selected_files: string[]) => call<Validation>('/api/validate', {labels, selected_files}),
  plots: (data_dir: string, xye_axis: string, xye_layout: string, selected_files: string[]) =>
    call<PlotsResponse>('/api/plots', {data_dir, xye_axis, xye_layout, selected_files}),
  submit: (request: JobRequest) => call<{job_id: string; output: string}>('/api/jobs', request),
  job: (since: number) => call<JobSnapshot>(`/api/job?since=${since}`),
  results: () => call<Results>('/api/results'),
  pick: (mode: 'dir' | 'save', initial: string) => call<{path: string}>('/api/pick', {mode, initial}),
  reveal: (target: 'output' | 'preview' | 'pptx') => call<{ok: boolean}>('/api/reveal', {target}),
  ping: () => call<{ok: boolean}>('/api/ping'),
};

export function bye(): void {
  navigator.sendBeacon(`/api/bye?t=${encodeURIComponent(token)}`, '{}');
}

export function previewImageUrl(graph: string, variant: string, version: number): string {
  const query = new URLSearchParams({graph, variant, v: String(version), t: token});
  return `/api/preview-image?${query.toString()}`;
}
