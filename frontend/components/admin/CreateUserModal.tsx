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
  error?: string | null;
  onChange: (form: UserFormState) => void;
  onClose: () => void;
  onSubmit: () => void;
}

export function CreateUserModal({
  open,
  form,
  loading,
  error,
  onChange,
  onClose,
  onSubmit,
}: CreateUserModalProps) {
  return (
    <Modal open={open} onClose={onClose} title="Create User">
      <div className="flex flex-col gap-4 py-2">
        <Input
          label="Email"
          name="email"
          type="email"
          autoComplete="email"
          value={form.email}
          onChange={(e) => onChange({ ...form, email: e.target.value })}
        />
        <Input
          label="Password"
          name="password"
          type="password"
          autoComplete="new-password"
          value={form.password}
          onChange={(e) => onChange({ ...form, password: e.target.value })}
        />
        <Input
          label="Full Name"
          name="full_name"
          autoComplete="name"
          value={form.full_name}
          onChange={(e) => onChange({ ...form, full_name: e.target.value })}
        />
        <Select
          label="Role"
          name="role"
          value={form.role}
          onChange={(e) => onChange({ ...form, role: e.target.value })}
        >
          {ROLES.map((role) => (
            <option key={role} value={role}>{role}</option>
          ))}
        </Select>
        <Input
          label="Department"
          name="department"
          value={form.department}
          onChange={(e) => onChange({ ...form, department: e.target.value })}
        />
        <Input
          label="Country"
          name="country"
          value={form.country}
          onChange={(e) => onChange({ ...form, country: e.target.value })}
        />
        {error && (
          <p
            role="alert"
            className="rounded-sm bg-error-soft px-3 py-2 text-sm leading-5 text-error-deep"
          >
            {error}
          </p>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={loading} onClick={onSubmit}>Create</Button>
        </div>
      </div>
    </Modal>
  );
}

export { EMPTY_USER_FORM };
