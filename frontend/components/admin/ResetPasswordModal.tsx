"use client";

import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";

interface ResetPasswordModalProps {
  /** The user whose password is being reset; null closes the modal. */
  user: { id: string; email?: string } | null;
  newPassword: string;
  loading: boolean;
  onChange: (newPassword: string) => void;
  onClose: () => void;
  onSubmit: () => void;
}

export function ResetPasswordModal({ user, newPassword, loading, onChange, onClose, onSubmit }: ResetPasswordModalProps) {
  return (
    <Modal open={!!user} onClose={onClose} title="Reset Password">
      <div className="flex flex-col gap-4 py-2">
        <Input label="New Password" type="password" value={newPassword} onChange={(e) => onChange(e.target.value)} />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="danger" loading={loading} onClick={onSubmit}>Reset</Button>
        </div>
      </div>
    </Modal>
  );
}
