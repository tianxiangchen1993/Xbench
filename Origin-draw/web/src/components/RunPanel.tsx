import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {HStack} from '@astryxdesign/core/HStack';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Text} from '@astryxdesign/core/Text';
import {VStack} from '@astryxdesign/core/VStack';
import {FolderOpen} from 'lucide-react';
import {useEffect, useRef} from 'react';

import type {JobAction, JobInfo} from '../api';

const ACTION_LABELS: Record<JobAction, string> = {
  preview: 'Generate preview',
  export: 'Export Origin Project',
  verify: 'Compare preview and export',
};

interface RunPanelProps {
  job: JobInfo | null;
  busy: boolean;
  progress: {done: number; total: number} | null;
  logs: string[];
  onReveal: (target: 'output' | 'preview' | 'pptx') => void;
}

export function RunPanel({job, busy, progress, logs, onReveal}: RunPanelProps) {
  const logRef = useRef<HTMLPreElement>(null);

  useEffect(() => {
    const element = logRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [logs.length]);

  return (
    <VStack gap={3}>
      {busy && job && (
        <VStack gap={1}>
          <ProgressBar
            label={`${ACTION_LABELS[job.action]}…`}
            value={progress?.done ?? 0}
            max={progress?.total ?? 1}
            isIndeterminate={progress === null}
            hasValueLabel={progress !== null}
            formatValueLabel={(value, max) => `${value} / ${max} plots`}
          />
          <Text color="secondary" size="sm">
            Origin Rendering in the background. Keep the app open until completion.
          </Text>
        </VStack>
      )}
      {busy && logs.some(l => l.startsWith('[powerpoint]')) && <Text size="sm">Exporting PPT, Pause other clipboard use.{logs.at(-1)}</Text>}
      {!busy && job?.status === 'success' && (
        <Banner
          status="success"
          title={`${ACTION_LABELS[job.action]} Complete`}
          description={job.action === 'export' && job.output ? job.output : undefined}
          collapsible={false}
          endContent={
            <HStack gap={2}>
              {job.action === 'export' && (
                <Button label="Show project" size="sm" icon={<FolderOpen size={14} />} onClick={() => onReveal('output')} />
              )}
              {job.pptx && <Button label="Show PowerPoint" size="sm" icon={<FolderOpen size={14} />} onClick={() => onReveal('pptx')} />}
              <Button label="Open image folder" size="sm" variant="ghost" onClick={() => onReveal('preview')} />
            </HStack>
          }
        />
      )}
      {!busy && job?.status === 'error' && (
        <Banner status="error" title={`${ACTION_LABELS[job.action]} Failed`} description={job.message} collapsible={{defaultIsOpen: false}}>
          {job.opju_saved && <Button label="Show saved project" size="sm" icon={<FolderOpen size={14} />} onClick={() => onReveal('output')} />}
          <pre className="od-log">{job.details}</pre>
        </Banner>
      )}
      <Collapsible trigger={<Text weight="medium">Run log · {logs.length} entries</Text>} defaultIsOpen={false}>
        <pre className="od-log" ref={logRef}>
          {logs.length === 0 ? 'No log entries' : logs.join('\n')}
        </pre>
      </Collapsible>
    </VStack>
  );
}
