import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {HStack} from '@astryxdesign/core/HStack';
import {Selector} from '@astryxdesign/core/Selector';
import {Spinner} from '@astryxdesign/core/Spinner';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {VStack} from '@astryxdesign/core/VStack';
import {LineChart, RotateCcw, Copy} from 'lucide-react';
import {useEffect, useMemo, useState} from 'react';

import type {AxisRanges, PlotRanges, PlotsResponse, Range} from '../api';
import {OriginChart} from './OriginChart';

interface DynamicPreviewProps {
  plots: PlotsResponse | null;
  loading: boolean;
  error: string | null;
  labels: Record<string, string>;
  ranges: PlotRanges;
  isDisabled: boolean;
  onInvalid: (invalid: boolean) => void;
  onRangesChange: (next: PlotRanges) => void;
}

const sameRange = (a: Range, b: Range) => a.every((value, index) => Math.abs(value - b[index]) < 1e-9);

export function DynamicPreview({plots, loading, error, labels, ranges, isDisabled, onRangesChange, onInvalid}: DynamicPreviewProps) {
  const [badX, setBadX] = useState(false);
  const [badY, setBadY] = useState(false);
  useEffect(() => {
    onInvalid(badX || badY);
    return () => onInvalid(false);
  }, [badX, badY, onInvalid]);
  const [selected, setSelected] = useState('');
  const [resetCount, setResetCount] = useState(0);

  useEffect(() => {
    if (plots && plots.graphs.length > 0 && !plots.graphs.some((graph) => graph.id === selected)) {
      setSelected(plots.graphs[0].id);
    }
  }, [plots, selected]);

  const graph = useMemo(() => plots?.graphs.find((item) => item.id === selected), [plots, selected]);
  const baseGraph = useMemo(
    () => (graph?.zoom_of ? plots?.graphs.find((item) => item.id === graph.zoom_of) : graph),
    [plots, graph],
  );

  const options = useMemo(() => {
    const groups = new Map<string, Array<{value: string; label: string}>>();
    for (const item of plots?.graphs ?? []) {
      const list = groups.get(item.group) ?? [];
      list.push({value: item.id, label: ranges[item.id] ? `${item.title} ●` : item.title});
      groups.set(item.group, list);
    }
    return [...groups.entries()].map(([title, items]) => ({type: 'section' as const, title, options: items}));
  }, [plots, ranges]);

  if (error) {
    return <EmptyState isCompact title="Cannot generate live preview" description={error} />;
  }
  if (loading && !plots) {
    return <Spinner label="Loading data and preparing preview…" />;
  }
  if (!plots || plots.graphs.length === 0 || !graph || !baseGraph) {
    return (
      <EmptyState
        isCompact
        icon={<LineChart size={28} />}
        title="No live preview yet"
        description="After scanning samples, the preview uses the same Origin plot formatting, Adjust the axis limits here."
      />
    );
  }

  const override = ranges[graph.id] ?? {};
  const xRange = override.x ?? graph.x_range;
  const yRange = override.y ?? graph.y_range;
  const modified = Boolean(override.x || override.y);

  const update = (axis: 'x' | 'y', value: Range) => {
    const base = axis === 'x' ? graph.x_range : graph.y_range;
    const next: AxisRanges = {...override};
    if (sameRange(value, base)) delete next[axis];
    else next[axis] = value;
    const all = {...ranges};
    if (next.x || next.y) all[graph.id] = next;
    else delete all[graph.id];
    onRangesChange(all);
  };

  const reset = () => {
    const all = {...ranges};
    delete all[graph.id];
    onRangesChange(all);
    setResetCount((count) => count + 1);
  };

  const applyToGroup = () => {
    const all = {...ranges};
    for (const other of plots.graphs) {
      if (other.id !== graph.id && other.group === graph.group && Boolean(other.zoom_of) === Boolean(graph.zoom_of)) {
        all[other.id] = {x: xRange, y: yRange};
      }
    }
    onRangesChange(all);
    setResetCount((count) => count + 1);
  };

  const groupSize = plots.graphs.filter((other) => other.group === graph.group && Boolean(other.zoom_of) === Boolean(graph.zoom_of)).length;

  return (
    <VStack gap={3}>
      <Selector label="Plot" value={graph.id} onChange={setSelected} options={options} hasSearch={plots.graphs.length > 8} />
      <div className="od-preview-frame" style={{padding: 0, minHeight: 0}}>
        <OriginChart graph={graph} series={baseGraph.series} style={plots.style} labels={labels} xRange={xRange} yRange={yRange} />
      </div>
      <HStack gap={2} align="center" wrap="wrap">
        <Text color="secondary" size="sm">
          Preview and Origin share export settings (font size 18/22 pt, line width 2 pt, frameless legend)
        </Text>
        {modified && <Badge variant="info" label="Range changed" />}
      </HStack>
      <AxisFields key={`${graph.id}-x-${resetCount}`} onInvalid={setBadX} label="X axis" range={xRange} isDisabled={isDisabled} onChange={(value) => update('x', value)} />
      <AxisFields key={`${graph.id}-y-${resetCount}`} onInvalid={setBadY} label="Y axis" range={yRange} isDisabled={isDisabled} onChange={(value) => update('y', value)} />
      <HStack gap={2} wrap="wrap">
        <Button label="Reset limits" size="sm" icon={<RotateCcw size={14} />} isDisabled={(!modified && !badX && !badY) || isDisabled} onClick={reset} />
        <Button
          label={`Apply to ${groupSize} plots`}
          size="sm"
          icon={<Copy size={14} />}
          isDisabled={groupSize < 2 || badX || badY || isDisabled}
          onClick={applyToGroup}
          tooltip="Copy both axes to other plots in this group with the same zoom level."
        />
      </HStack>
    </VStack>
  );
}

function parse(text: string): number | null {
  const value = Number(text.trim());
  return text.trim() !== '' && Number.isFinite(value) ? value : null;
}

function AxisFields({label, range, isDisabled, onChange, onInvalid}: {onInvalid: (bad: boolean) => void; label: string; range: Range; isDisabled: boolean; onChange: (range: Range) => void}) {
  const [texts, setTexts] = useState<[string, string, string]>(() => range.map((value) => String(value)) as [string, string, string]);
  const values = texts.map(parse);
  const invalid =
    values.some((value) => value === null) ||
    (values[0] as number) >= (values[1] as number) ||
    (values[2] as number) <= 0;

  useEffect(() => {
    onInvalid(invalid);
    return () => onInvalid(false);
  }, [invalid, onInvalid]);

  const change = (index: number, text: string) => {
    const next = [...texts] as [string, string, string];
    next[index] = text;
    setTexts(next);
    const parsed = next.map(parse);
    if (parsed.every((value) => value !== null) && (parsed[0] as number) < (parsed[1] as number) && (parsed[2] as number) > 0) {
      onChange(parsed as Range);
    }
  };

  const names = ['From', 'To', 'Major tick step'];
  return (
    <HStack gap={2} align="end">
      <div style={{width: 48, paddingBottom: 8}}>
        <Text weight="medium">{label}</Text>
      </div>
      {names.map((name, index) => (
        <div key={name} style={{flex: 1, minWidth: 0}}>
          <TextInput
            label={`${label} ${name}`}
            size="sm"
            width="100%"
            inputMode="decimal"
            value={texts[index]}
            onChange={(text) => change(index, text)}
            isDisabled={isDisabled}
            description={name}
            status={invalid ? {type: 'error'} : undefined}
          />
        </div>
      ))}
    </HStack>
  );
}
