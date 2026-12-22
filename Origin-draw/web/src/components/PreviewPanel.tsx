import {Badge} from '@astryxdesign/core/Badge';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {HStack} from '@astryxdesign/core/HStack';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Selector} from '@astryxdesign/core/Selector';
import {Text} from '@astryxdesign/core/Text';
import {VStack} from '@astryxdesign/core/VStack';
import {ImageOff} from 'lucide-react';
import {useEffect, useMemo, useState} from 'react';

import {previewImageUrl} from '../api';
import type {PreviewItem, VerifyRow} from '../api';

interface PreviewPanelProps {
  previews: PreviewItem[];
  verify: VerifyRow[];
}

type Variant = 'main' | 'exported' | 'diff';

export function PreviewPanel({previews, verify}: PreviewPanelProps) {
  const [selected, setSelected] = useState<string>('');
  const [variant, setVariant] = useState<Variant>('main');

  useEffect(() => {
    if (previews.length > 0 && !previews.some((item) => item.id === selected)) setSelected(previews[0].id);
  }, [previews, selected]);

  const current = useMemo(() => previews.find((item) => item.id === selected), [previews, selected]);
  const verifyRow = verify.find((row) => row.id === selected);
  const effectiveVariant: Variant = variant === 'diff' && !verifyRow?.has_diff ? 'main' : variant;

  const options = useMemo(() => {
    const groups = new Map<string, Array<{value: string; label: string}>>();
    for (const item of previews) {
      const list = groups.get(item.group) ?? [];
      list.push({value: item.id, label: item.title});
      groups.set(item.group, list);
    }
    return [...groups.entries()].map(([title, items]) => ({type: 'section' as const, title, options: items}));
  }, [previews]);

  if (previews.length === 0) {
    return (
      <EmptyState
        isCompact
        icon={<ImageOff size={28} />}
        title="No available Origin plots"
        description="Select Generate preview to render the graphs in Origin."
      />
    );
  }

  return (
    <VStack gap={3}>
      <Selector label="Plot" value={selected} onChange={setSelected} options={options} hasSearch={previews.length > 8} />
      {verify.length > 0 && (
        <SegmentedControl label="Preview source" value={effectiveVariant} onChange={(value) => setVariant(value as Variant)} size="sm">
          <SegmentedControlItem value="main" label="Preview" />
          <SegmentedControlItem value="exported" label="Reopened export" />
          <SegmentedControlItem value="diff" label="Difference image" isDisabled={!verifyRow?.has_diff} />
        </SegmentedControl>
      )}
      {current && (
        <div className="od-preview-frame">
          <img
            key={`${current.id}-${effectiveVariant}-${current.version}`}
            src={previewImageUrl(current.id, effectiveVariant, current.version)}
            alt={current.title}
          />
        </div>
      )}
      {verifyRow && (
        <HStack gap={2} align="center">
          <Badge variant={verifyRow.matches ? 'success' : 'error'} label={verifyRow.matches ? 'Pixel match' : 'Differences detected'} />
          <Text color="secondary" size="sm" hasTabularNumbers>
            Different pixels {verifyRow.differing_pixels} · Largest channel difference {verifyRow.max_channel_difference}
          </Text>
        </HStack>
      )}
      {verify.length > 0 && (
        <Text color="secondary" size="sm">
          Total {verify.length} plots, {verify.filter((row) => row.matches).length} exact pixel matches
        </Text>
      )}
    </VStack>
  );
}
