"use client";

/**
 * Role options shared by the admin user modals. Mirrors backend
 * `app.models.schemas.ROLES` (excluding Administrator-only semantics —
 * Administrators can assign any role).
 */
export const ROLES = ["Employee", "Administrator", "Engineering", "HR", "Finance"] as const;

export interface UserFormState {
  email: string;
  password: string;
  full_name: string;
  role: string;
  department: string;
  country: string;
}

export const EMPTY_USER_FORM: UserFormState = {
  email: "",
  password: "",
  full_name: "",
  role: "Employee",
  department: "Engineering",
  country: "US",
};

export interface EditFormState {
  role: string;
  department: string;
  country: string;
  is_active: boolean;
}
