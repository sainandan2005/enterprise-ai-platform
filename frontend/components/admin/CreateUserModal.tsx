"use client";

import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Input";
import { Input } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
import {
  EMPTY_USER_FORM,
  ROLES,
  type EditFormState,
  type UserFormState,
} from "./user-forms";

interface CreateUserModalProps {
  open: boolean;
  form: UserFormState;
  loading: boolean;
  onChange: (form: UserFormState) => void;
  onClose: () => void;
  onSubmit: () => void;
}

export function CreateUserModal({ open, form, loading, onChange, onClose, onSubmit }: CreateUserModalProps) {
  return (
    <Modal open={open} onClose={onClose} title="Create User">
      <div className="flex flex-col gap-4 py-2">
        <Input label="Email" value={form.email} onChange={(e) => onChange({ ...form, email: e.target.value })} />
        <Input label="Password" type="password" value={form.password} onChange={(e) => onChange({ ...form, password: e.target.value })} />
        <Input label="Full Name" value={form.full_name} onChange={(e) => onChange({ ...form, full_name: e.target.value })} />
        <Select label="Role" value={form.role} onChange={(e) => onChange({ ...form, role: e.target.value })}>
          {ROLES.map((role) => (
            <option key={role} value={role}>{role}</option>
          ))}
        </Select>
        <Input label="Department" value={form.department} onChange={(e) => onChange({ ...form, department: e.target.value })} />
        <Input label="Country" value={form.country} onChange={(e) => onChange({ ...form, country: e.target.value })} />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={loading} onClick={onSubmit}>Create</Button>
        </div>
      </div>
    </Modal>
  );
}

export { EMPTY_USER_FORM };
