"use client";

import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Input";
import { Input } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
import { ROLES, type EditFormState } from "./user-forms";

interface EditUserModalProps {
  /** The user being edited; null closes the modal. */
  user: { id: string; email?: string } | null;
  form: EditFormState;
  loading: boolean;
  onChange: (form: EditFormState) => void;
  onClose: () => void;
  onSubmit: () => void;
}

export function EditUserModal({ user, form, loading, onChange, onClose, onSubmit }: EditUserModalProps) {
  return (
    <Modal open={!!user} onClose={onClose} title="Edit User">
      <div className="flex flex-col gap-4 py-2">
        <Select label="Role" value={form.role} onChange={(e) => onChange({ ...form, role: e.target.value })}>
          {ROLES.map((role) => (
            <option key={role} value={role}>{role}</option>
          ))}
        </Select>
        <Input label="Department" value={form.department} onChange={(e) => onChange({ ...form, department: e.target.value })} />
        <Input label="Country" value={form.country} onChange={(e) => onChange({ ...form, country: e.target.value })} />
        <Select label="Status" value={form.is_active ? "true" : "false"} onChange={(e) => onChange({ ...form, is_active: e.target.value === "true" })}>
          <option value="true">Active</option>
          <option value="false">Inactive</option>
        </Select>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={loading} onClick={onSubmit}>Save</Button>
        </div>
      </div>
    </Modal>
  );
}
