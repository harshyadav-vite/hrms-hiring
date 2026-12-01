import { z } from "zod";
import { MIN_PASSWORD_LENGTH } from "@/shared/components/fields/PasswordField";

const password = z
  .string()
  .min(MIN_PASSWORD_LENGTH, `Use at least ${MIN_PASSWORD_LENGTH} characters`)
  .max(128, "Use at most 128 characters");

const identity = {
  fullName: z.string().trim().min(1, "Enter the full name").max(200, "Use at most 200 characters"),
  email: z.string().trim().min(1, "Enter the email").email("Enter a valid email address"),
  employeeId: z
    .string()
    .trim()
    .min(1, "Enter the employee ID")
    .max(40, "Use at most 40 characters"),
  isTechnicalAdmin: z.boolean(),
};

export const createUserSchema = z.object({ ...identity, initialPassword: password });
export type CreateUserValues = z.infer<typeof createUserSchema>;

export const editUserSchema = z.object({ ...identity, initialPassword: z.string() });
export type EditUserValues = z.infer<typeof editUserSchema>;

export const resetPasswordSchema = z.object({ temporaryPassword: password });
export type ResetPasswordValues = z.infer<typeof resetPasswordSchema>;
