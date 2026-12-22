import {Button} from '@astryxdesign/core/Button';
import {HStack} from '@astryxdesign/core/HStack';
import {TextInput} from '@astryxdesign/core/TextInput';
import {FolderOpen} from 'lucide-react';

interface PathFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  onPick: () => void;
  description?: string;
  placeholder?: string;
  isDisabled?: boolean;
}

export function PathField({label, value, onChange, onPick, description, placeholder, isDisabled}: PathFieldProps) {
  return (
    <HStack gap={2} vAlign="end">
      <div style={{flex: 1, minWidth: 0}}>
        <TextInput
          label={label}
          value={value}
          onChange={onChange}
          description={description}
          placeholder={placeholder}
          isDisabled={isDisabled}
          width="100%"
          hasClear
        />
      </div>
      <Button
        label="Browse…"
        icon={<FolderOpen size={16} />}
        onClick={onPick}
        isDisabled={isDisabled}
        tooltip="Open the system file picker"
      />
    </HStack>
  );
}
