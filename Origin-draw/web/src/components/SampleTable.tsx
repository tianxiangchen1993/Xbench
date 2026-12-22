import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {HStack} from '@astryxdesign/core/HStack';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {FileSearch, RotateCcw, Trash2} from 'lucide-react';

import type {ScanRow, Validation} from '../api';

interface SampleTableProps {
  rows: ScanRow[] | null;
  labels: Record<string, string>;
  validation: Validation | null;
  selected: string[];
  isDisabled: boolean;
  onSelect: (files: string[]) => void;
  onLabelChange: (sourceKey: string, label: string) => void;
}

export function SampleTable({rows, labels, validation, selected, isDisabled, onLabelChange, onSelect}: SampleTableProps) {
  if (!rows) return <EmptyState isCompact icon={<FileSearch size={28} />} title="No sample scan yet" description="Filter by sample, format or individual file." />;
  if (!rows.length) return <EmptyState isCompact title="No supported data files found" description="Supports xye / iq / sq / fq / gr / lorch.gr / fgr." />;
  const all = rows.flatMap(row => row.files);
  const keep = new Set(selected);
  function change(files: ScanRow['files'], include: boolean) {
    const next = new Set(keep);
    for (const {path} of files) {
      if (include) next.add(path);
      else next.delete(path);
    }
    onSelect(Array.from(next));
  }
  function checkbox(files: ScanRow['files'], name: string) {
    const count = files.filter(f => keep.has(f.path)).length;
    return <input type="checkbox" aria-label={name} disabled={isDisabled} checked={count === files.length}
      ref={node => {if (node) node.indeterminate = count > 0 && count < files.length;}}
      onChange={e => change(files, e.target.checked)} />;
  }
  return (
    <>
      <HStack gap={2} wrap="wrap" align="center">
        <Button size="sm" label="Restore all" isDisabled={isDisabled || keep.size === all.length} onClick={() => change(all, true)} />
        <Button size="sm" label="Clear selection" isDisabled={isDisabled || !keep.size} onClick={() => change(all, false)} />
        <Text color="secondary" size="sm">Selected {keep.size} / {all.length} files</Text>
      </HStack>
      <HStack gap={2} wrap="wrap">
        {Array.from(new Set(all.map(f => f.kind))).map(kind => {
          const files = all.filter(f => f.kind === kind);
          return <label key={kind} style={{fontSize: 13}}>{checkbox(files, kind)} {kind.toUpperCase()} ({files.filter(f => keep.has(f.path)).length}/{files.length})</label>;
        })}
      </HStack>
      <div style={{maxHeight: 420, overflow: 'auto', paddingRight: 6}}>
        {rows.map(row => {
          const count = row.files.filter(f => keep.has(f.path)).length;
          const issue = validation?.errors.find(e => e.source_key === row.source_key);
          const warn = validation?.warnings.find(w => w.source_keys.includes(row.source_key));
          return (
            <div key={row.source_key} style={{padding: '9px 1px', borderBottom: '1px solid #8795a433'}}>
              <div style={{display: 'grid', gridTemplateColumns: 'auto minmax(76px,1fr) minmax(98px,1.2fr) auto', gap: 8, alignItems: 'center'}}>
                {checkbox(row.files, row.detected_label + ' all files')}
                <div style={{overflowWrap:'anywhere', opacity: count ? 1 : .5}}>
                  <Text weight="medium">{row.detected_label}</Text>
                  <div style={{fontSize: 11, marginTop: 3}}>{count ? row.data_kinds.map(k => k.toUpperCase()).join(' · ') : 'Removed'}</div>
                </div>
                <TextInput label={row.detected_label + ' final label'} isLabelHidden size="sm" width="100%"
                  value={labels[row.source_key] ?? row.detected_label}
                  onChange={value => onLabelChange(row.source_key, value)} isDisabled={isDisabled || !count}
                  status={issue ? {type:'error', message:issue.message} : warn ? {type:'warning', message:warn.message} : undefined}
                  statusVariant="tooltip" />
                <Button size="sm" variant="ghost" label={count ? 'Remove' : 'Restore'} icon={count ? <Trash2 size={14} /> : <RotateCcw size={14} />}
                  isDisabled={isDisabled} onClick={() => change(row.files, !count)} />
              </div>
              <details style={{paddingLeft: 28, fontSize: 12, marginTop: 4}}>
                <summary style={{cursor:'pointer'}}>Select individual files ({count}/{row.files.length})</summary>
                {row.files.map(file => (
                  <label key={file.path} style={{display:'block', overflowWrap:'anywhere', marginBlock: 6}}>
                    {checkbox([file], file.path)} {file.path}
                  </label>
                ))}
                <Button size="sm" variant="ghost" label="Reset label" isDisabled={isDisabled || !count}
                  onClick={() => onLabelChange(row.source_key, row.detected_label)} />
              </details>
            </div>
          );
        })}
      </div>
    </>
  );
}
