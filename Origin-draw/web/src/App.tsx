import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {Heading} from '@astryxdesign/core/Heading';
import {HStack} from '@astryxdesign/core/HStack';
import {Layout, LayoutContent, LayoutFooter, LayoutHeader, LayoutPanel} from '@astryxdesign/core/Layout';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Selector} from '@astryxdesign/core/Selector';
import {Spinner} from '@astryxdesign/core/Spinner';
import {Text} from '@astryxdesign/core/Text';
import {VStack} from '@astryxdesign/core/VStack';
import {Eye, GitCompareArrows, ScanSearch, Sparkles} from 'lucide-react';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';

import {ApiError, api, bye} from './api';
import type {
  Defaults,
  JobAction,
  JobInfo,
  JobSnapshot,
  PlotRanges,
  PlotsResponse,
  PreviewItem,
  ScanRow,
  Validation,
  VerifyRow,
} from './api';
import {DynamicPreview} from './components/DynamicPreview';
import {PathField} from './components/PathField';
import {PreviewPanel} from './components/PreviewPanel';
import {RunPanel} from './components/RunPanel';
import {SampleTable} from './components/SampleTable';
import type {ThemeMode} from './main';

const AXIS_OPTIONS = [
  {value: 'auto', label: 'Auto'},
  {value: 'xrd', label: 'XRD: 2theta (deg.)'},
  {value: 'nd', label: 'ND: d spacing (Angstrom)'},
];
const LAYOUT_OPTIONS = [
  {value: 'auto', label: 'Auto'},
  {value: 'standard', label: 'Standard: X / Y [/ Error]'},
  {value: 'rietveld', label: 'Refinement: X / Yobs / Ycalc / Ydiff'},
];

interface Notice {
  status: 'error' | 'warning' | 'info';
  title: string;
  description?: string;
}

interface AppProps {
  mode: ThemeMode;
  onModeChange: (mode: ThemeMode) => void;
}

export function App({mode, onModeChange}: AppProps) {
  const [defaults, setDefaults] = useState<Defaults | null>(null);
  const [dataDir, setDataDir] = useState('');
  const [output, setOutput] = useState('');
  const [previewDir, setPreviewDir] = useState('');
  const [axis, setAxis] = useState('auto');
  const [layout, setLayout] = useState('auto');
  const [outputTouched, setOutputTouched] = useState(false);

  const [selected, setSelected] = useState<string[]>([]);
  const [compose, setCompose] = useState(true);
  const [powerpoint, setPowerpoint] = useState(true);
  const [invalidAxis, setInvalidAxis] = useState(false);
  const [rows, setRows] = useState<ScanRow[] | null>(null);
  const [scannedDir, setScannedDir] = useState('');
  const [forceStale, setForceStale] = useState(false);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [validation, setValidation] = useState<Validation | null>(null);
  const [scanning, setScanning] = useState(false);

  const [job, setJob] = useState<JobInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<{done: number; total: number} | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [previews, setPreviews] = useState<PreviewItem[]>([]);
  const [verify, setVerify] = useState<VerifyRow[]>([]);
  const [notice, setNotice] = useState<Notice | null>(null);

  const [plots, setPlots] = useState<PlotsResponse | null>(null);
  const [plotsLoading, setPlotsLoading] = useState(false);
  const [plotsError, setPlotsError] = useState<string | null>(null);
  const [ranges, setRanges] = useState<PlotRanges>({});
  const [previewTab, setPreviewTab] = useState<'dynamic' | 'origin'>('dynamic');

  const nextLog = useRef(0);
  const jobId = useRef<string | null>(null);
  const wasBusy = useRef(false);

  const applySnapshot = useCallback((snapshot: JobSnapshot, replace: boolean) => {
    setJob(snapshot.job);
    setBusy(snapshot.busy);
    setProgress(snapshot.progress);
    setLogs((previous) => (replace ? snapshot.logs : [...previous, ...snapshot.logs]));
    nextLog.current = snapshot.next;
    jobId.current = snapshot.job?.job_id ?? null;
  }, []);

  const loadResults = useCallback(async () => {
    try {
      const results = await api.results();
      setPreviews(results.previews);
      setVerify(results.verify);
    } catch {
      setPreviews([]);
    }
  }, []);

  useEffect(() => {
    api
      .state()
      .then((state) => {
        setDefaults(state.defaults);
        setDataDir(state.defaults.data_dir);
        setOutput(state.defaults.output);
        setPreviewDir(state.defaults.preview_dir);
        setAxis(state.defaults.xye_axis);
        setLayout(state.defaults.xye_layout);
        applySnapshot(state, true);
        return loadResults();
      })
      .catch((error: unknown) => setNotice({status: 'error', title: 'Cannot connect to local service', description: String(error)}));
  }, [applySnapshot, loadResults]);

  useEffect(() => {
    let failures = 0;
    const timer = window.setInterval(() => {
      api
        .ping()
        .then(() => {
          failures = 0;
        })
        .catch(() => {
          failures += 1;
          if (failures === 2) {
            setNotice({
              status: 'error',
              title: 'Disconnected from local service',
              description: 'Close this window, Restart“RunOrigin.cmd”.',
            });
          }
        });
    }, 3000);
    window.addEventListener('pagehide', bye);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('pagehide', bye);
    };
  }, []);

  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => {
      api
        .job(nextLog.current)
        .then(async (snapshot) => {
          const changedJob = snapshot.job?.job_id !== jobId.current;
          applySnapshot(changedJob ? await api.job(0) : snapshot, changedJob);
        })
        .catch(() => undefined);
    }, 900);
    return () => window.clearInterval(timer);
  }, [busy, applySnapshot]);

  useEffect(() => {
    if (wasBusy.current && !busy) void loadResults();
    wasBusy.current = busy;
  }, [busy, loadResults]);

  useEffect(() => {
    let current = true;
    setValidation(null);
    if (!rows?.length || !selected.length) return;
    const timer = window.setTimeout(() => {
      api.validate(labels, selected).then((v) => {if (current) setValidation(v);})
        .catch((err) => {if (current) setNotice({status: 'error', title: 'Validation failed', description: String(err)});});
    }, 180);
    return () => {current = false; window.clearTimeout(timer);};
  }, [rows, labels, selected]);

  const isStale = rows !== null && (forceStale || dataDir.trim() !== scannedDir);
  const selectedCount = useMemo(() => {
    const keep = new Set(selected);
    return rows?.filter(row => row.files.some(file => keep.has(file.path))).length ?? 0;
  }, [rows, selected]);
  const canRun = selectedCount > 0 && !!plots?.graphs.length && !plotsLoading && !invalidAxis && !isStale && validation?.valid === true && !busy && !scanning;

  const pick = useCallback(async (mode: 'dir' | 'save', current: string, apply: (path: string) => void) => {
    try {
      const {path} = await api.pick(mode, current);
      if (path) apply(path);
    } catch (error) {
      setNotice({status: 'error', title: 'Cannot open file picker', description: String(error)});
    }
  }, []);

  const scan = useCallback(async () => {
    setScanning(true);
    setPreviews([]);
    setVerify([]);
    setNotice(null);
    try {
      const result = await api.scan(dataDir);
      setRows(result.rows);
      setDataDir(result.data_dir);
      setSelected(result.rows.flatMap((row) => row.files.map(file => file.path)));
      setScannedDir(result.data_dir);
      setForceStale(false);
      setLabels(Object.fromEntries(result.rows.map((row) => [row.source_key, row.detected_label])));
      setRanges({});
      if (!outputTouched) setOutput(result.suggested_output);
      if (result.rows.length === 0) {
        setNotice({status: 'warning', title: 'No supported data files found'});
        setPlots(null);
      } else {
        setPreviewTab('dynamic');
      }
    } catch (error) {
      setRows(null);
      setPlots(null);
      setNotice({status: 'error', title: 'Scan failed', description: error instanceof Error ? error.message : String(error)});
    } finally {
      setScanning(false);
    }
  }, [dataDir, outputTouched]);

  useEffect(() => {
    let current = true;
    setPreviews([]);
    setVerify([]);
    setPlots(null);
    setInvalidAxis(false);
    setPlotsError(null);
    setPlotsLoading(false);
    if (!rows?.length || !selected.length || isStale) return;
    setPreviewTab('dynamic');
    setPlotsLoading(true);
    const timer = window.setTimeout(() => {
      api.plots(scannedDir, axis, layout, selected)
        .then((result) => {if (current) setPlots(result);})
        .catch((error) => {if (current) setPlotsError(error instanceof Error ? error.message : String(error));})
        .finally(() => {if (current) setPlotsLoading(false);});
    }, 180);
    return () => {current = false; window.clearTimeout(timer);};
  }, [axis, layout, rows, scannedDir, selected, isStale]);

  const run = useCallback(
    async (action: JobAction) => {
      setNotice(null);
      try {
        if (!canRun) return;
        const known = new Set(plots?.graphs.map((graph) => graph.id));
        const plotRanges = Object.fromEntries(Object.entries(ranges).filter(([id]) => known.has(id)));
        await api.submit({
          action,
          data_dir: dataDir,
          output,
          preview_dir: previewDir,
          xye_axis: axis,
          xye_layout: layout,
          labels,
          plot_ranges: plotRanges,
          selected_files: selected,
          compose,
          powerpoint: action === 'export' && powerpoint,
        });
        setBusy(true);
        setLogs([]);
        nextLog.current = 0;
        jobId.current = null;
        setPreviews([]);
        setVerify([]);
        const snapshot = await api.job(0);
        applySnapshot(snapshot, true);
        if (!snapshot.busy) void loadResults();
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) setForceStale(error.message.includes('Rescan'));
        setNotice({status: 'error', title: 'Cannot start job', description: error instanceof Error ? error.message : String(error)});
      }
    },
    [applySnapshot, axis, dataDir, labels, layout, output, previewDir, plots, ranges, selected, compose, powerpoint, canRun, loadResults],
  );

  const reveal = useCallback((target: 'output' | 'preview' | 'pptx') => {
    api.reveal(target).catch((error: unknown) => setNotice({status: 'error', title: 'Cannot open location', description: String(error)}));
  }, []);

  const summary = useMemo(() => {
    if (rows === null) return 'Scan a data directory first';
    if (isStale) return 'The data directory changed. Scan again.';
    if (!selected.length) return 'Select at least one file';
    if (invalidAxis) return 'Check the start, end or tick interval';
    if (plotsLoading) return 'Generating preview for selection…';
    if (plotsError) return 'Check format or remove the affected files';
    if (validation && !validation.valid) return `Found ${validation.errors.length} label errors`;
    if (validation && validation.warnings.length > 0) return `${selectedCount} samples · ${validation.warnings.length} duplicate label warnings`;
    const modified = plots?.graphs.filter(g => ranges[g.id]).length ?? 0;
    return `${selectedCount} samples · ${selected.length} files · ${modified} plots with custom limits`;
  }, [rows, isStale, validation, selected, invalidAxis, plotsError, plotsLoading, selectedCount, ranges, plots]);

  if (defaults === null) {
    return (
      <div style={{display: 'grid', placeItems: 'center', height: '100%'}}>
        {notice ? <Banner status="error" title={notice.title} description={notice.description} /> : <Spinner label="Connecting to local service…" />}
      </div>
    );
  }

  return (
    <div className="od-page">
      <Layout
        contentWidth={1240}
        header={
          <LayoutHeader hasDivider>
            <HStack hAlign="between" align="center" gap={4}>
              <VStack gap={0.5}>
                <Heading level={1}>
                  Origin Total Scattering
                </Heading>
                <Text color="secondary" size="sm">
                  Select data, arrange Origin graphs and export editable slides
                </Text>
              </VStack>
              <HStack gap={3} align="center">
                {busy && <Spinner size="sm" label="Running" />}
                <SegmentedControl label="Appearance" value={mode} onChange={(value) => onModeChange(value as ThemeMode)} size="sm">
                  <SegmentedControlItem value="system" label="System" />
                  <SegmentedControlItem value="light" label="Light" />
                  <SegmentedControlItem value="dark" label="Dark" />
                </SegmentedControl>
              </HStack>
            </HStack>
          </LayoutHeader>
        }
        content={
          <LayoutContent>
            <VStack gap={4} paddingBlock={1}>
              {notice && <Banner status={notice.status} title={notice.title} description={notice.description} isDismissable onDismiss={() => setNotice(null)} collapsible={false} />}

              <Card padding={4}>
                <VStack gap={3}>
                  <StepHeading step="1" title="Choose data directory" hint="Search subdirectories for XYE, IQ, SQ, FQ, GR and FGR files." />
                  <PathField
                    label="Data directory"
                    value={dataDir}
                    onChange={setDataDir}
                    isDisabled={busy}
                    onPick={() => void pick('dir', dataDir, setDataDir)}
                    placeholder={'C:\\data\\samples'}
                  />
                  <HStack gap={2} align="center">
                    <Button
                      label="Scan samples"
                      variant="primary"
                      icon={<ScanSearch size={16} />}
                      isLoading={scanning}
                      isDisabled={busy || dataDir.trim() === ''}
                      onClick={() => void scan()}
                    />
                    {isStale && <Badge variant="warning" label="Rescan needed" />}
                  </HStack>
                </VStack>
              </Card>

              <Card padding={4}>
                <VStack gap={3}>
                  <HStack hAlign="between" align="center">
                    <StepHeading step="2" title="Confirm sample labels and formats" hint="Exclude files from this run or restore them. The source files stay on disk." />
                    {rows !== null && rows.length > 0 && <Badge variant="neutral" label={`${selectedCount}/${rows.length} samples`} />}
                  </HStack>
                  {rows?.some(row => row.files.some(file => file.kind === 'xye' && selected.includes(file.path))) && (
                    <VStack gap={1}>
                      <HStack gap={3} wrap="wrap">
                        <Selector label="XYE horizontal axis" options={AXIS_OPTIONS} value={axis} onChange={(v) => {setAxis(v); setRanges({});}} isDisabled={busy} />
                        <Selector label="XYE column layout" options={LAYOUT_OPTIONS} value={layout} onChange={(v) => {setLayout(v); setRanges({});}} isDisabled={busy} />
                      </HStack>
                      <Text size="sm" color="secondary">Changing XYE axis or column layout resets ranges.</Text>
                    </VStack>
                  )}
                  <SampleTable
                    rows={rows}
                    selected={selected}
                    onSelect={(files) => {setSelected(files); setValidation(null);}}
                    labels={labels}
                    validation={validation}
                    isDisabled={busy}
                    onLabelChange={(key, value) => {setLabels((previous) => ({...previous, [key]: value})); setPreviews([]); setVerify([]);}}
                  />
                </VStack>
              </Card>

              <Card padding={4}>
                <VStack gap={3}>
                  <StepHeading step="3" title="Output" hint="A numbered suffix keeps existing files intact." />
                  <PathField
                    label="Origin project (.opju)"
                    value={output}
                    onChange={(value) => {
                      setOutputTouched(true);
                      setOutput(value);
                    }}
                    isDisabled={busy}
                    onPick={() =>
                      void pick('save', output, (path) => {
                        setOutputTouched(true);
                        setOutput(path);
                      })
                    }
                  />
                  <HStack gap={3} wrap="wrap">
                    <label><input type="checkbox" checked={compose} disabled={busy}
                      onChange={e => {setCompose(e.target.checked); if (!e.target.checked) setPowerpoint(false);}} /> Keep source graphs and create multi-panel Origin pages</label>
                    <label><input type="checkbox" checked={powerpoint} disabled={busy}
                      onChange={e => {setPowerpoint(e.target.checked); if (e.target.checked) setCompose(true);}} /> Also export editable PowerPoint</label>
                  </HStack>
                  {plots && <Text color="secondary" size="sm">Expected {plots.graphs.length} source graphs
                    {compose && <> · {plots.panels} combined pages</>}
                    {powerpoint && <> · {plots.slides} PowerPoint slides with {plots.objects} Origin objects</>}</Text>}
                  {powerpoint && <Text color="secondary" size="sm">The presentation uses the project name. Keep the clipboard free during export.</Text>}
                  <Collapsible trigger={<Text weight="medium">Advanced settings</Text>} defaultIsOpen={false}>
                    <VStack gap={3} paddingBlockStart={2}>
                      <PathField
                        label="Preview directory"
                        value={previewDir}
                        onChange={setPreviewDir}
                        isDisabled={busy}
                        onPick={() => void pick('dir', previewDir, setPreviewDir)}
                      />
                      <HStack>
                        <Button
                          label="Compare preview and export"
                          icon={<GitCompareArrows size={16} />}
                          isDisabled={!canRun}
                          onClick={() => void run('verify')}
                          tooltip="Export and reopen a temporary project, Compare previews pixel by pixel"
                        />
                      </HStack>
                    </VStack>
                  </Collapsible>
                </VStack>
              </Card>
            </VStack>
          </LayoutContent>
        }
        end={
          <LayoutPanel hasDivider width="clamp(420px, 44vw, 660px)" role="complementary" label="Preview and progress" isScrollable>
            <VStack gap={4}>
              <VStack gap={3}>
                <HStack hAlign="between" align="center" gap={2}>
                  <Heading level={2}>Preview</Heading>
                  <SegmentedControl label="Preview type" value={previewTab} onChange={(value) => setPreviewTab(value as 'dynamic' | 'origin')} size="sm">
                    <SegmentedControlItem value="dynamic" label="Live preview" />
                    <SegmentedControlItem value="origin" label={`Origin plots${previews.length > 0 ? ` (${previews.length})` : ''}`} />
                  </SegmentedControl>
                </HStack>
                {previewTab === 'dynamic' ? (
                  <DynamicPreview
                    plots={plots}
                    loading={plotsLoading}
                    error={plotsError}
                    labels={labels}
                    ranges={ranges}
                    isDisabled={busy}
                    onRangesChange={(next) => {setRanges(next); setPreviews([]); setVerify([]);}}
                    onInvalid={setInvalidAxis}
                  />
                ) : (
                  <PreviewPanel previews={previews} verify={verify} />
                )}
              </VStack>
              <VStack gap={2}>
                <Heading level={2}>
                  Run status
                </Heading>
                <RunPanel job={job} busy={busy} progress={progress} logs={logs} onReveal={reveal} />
              </VStack>
            </VStack>
          </LayoutPanel>
        }
        footer={
          <LayoutFooter hasDivider>
            <HStack hAlign="between" align="center" gap={3}>
              <Text color={isStale || (validation && !validation.valid) ? 'primary' : 'secondary'}>
                {isStale || (validation && !validation.valid) ? (
                  <span style={{color: 'var(--color-text-error)'}}>{summary}</span>
                ) : (
                  summary
                )}
              </Text>
              <HStack gap={2}>
                <Button
                  label="Generate preview"
                  icon={<Eye size={16} />}
                  isLoading={busy && job?.action === 'preview'}
                  isDisabled={!canRun}
                  onClick={() => void run('preview')}
                />
                <Button
                  label={powerpoint ? 'Export Origin and PowerPoint' : 'Create Origin project'}
                  variant="primary"
                  icon={<Sparkles size={16} />}
                  isLoading={busy && job?.action === 'export'}
                  isDisabled={!canRun}
                  onClick={() => void run('export')}
                />
              </HStack>
            </HStack>
          </LayoutFooter>
        }
      />
    </div>
  );
}

function StepHeading({step, title, hint}: {step: string; title: string; hint: string}) {
  return (
    <HStack gap={3} align="center">
      <Badge variant="info" label={step} />
      <VStack gap={0}>
        <Heading level={2}>
          {title}
        </Heading>
        <Text color="secondary" size="sm">
          {hint}
        </Text>
      </VStack>
    </HStack>
  );
}
