import { zodResolver } from "@hookform/resolvers/zod";
import { Button } from "@mui/material";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { TextField } from "@/shared/components/fields/TextField";

const schema = z.object({
  email: z
    .string()
    .trim()
    .min(1, "Enter your email address")
    .max(254, "That email address is too long")
    .email("Enter a valid email address, like name@example.com"),
});
type Values = z.infer<typeof schema>;

/** Step 1: the address the application is for. A code is sent to it in the next step. */
export function EmailStep(props: {
  initial?: string;
  notice?: string;
  onSubmit(email: string): void;
}) {
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { email: props.initial ?? "" },
  });
  const submit = form.handleSubmit((values) => props.onSubmit(values.email.trim()));
  return (
    <section aria-labelledby="apply-email-h" className="flex flex-col gap-3">
      <h2 id="apply-email-h" className="m-0 text-xl">
        Your email address
      </h2>
      <p className="m-0 text-ink-2">
        We will send a 6-digit code to this address to check it is yours. We use it only for this
        application.
      </p>
      {props.notice ? (
        <p role="status" className="m-0 text-ink-2">
          {props.notice}
        </p>
      ) : null}
      <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-4">
        <TextField<Values>
          control={form.control}
          name="email"
          label="Email address"
          type="email"
          required
          autoComplete="email"
          inputMode="email"
          hint="For example name@example.com"
        />
        <div>
          <Button type="submit" variant="contained" size="large" sx={{ minHeight: 48 }}>
            Send me a code
          </Button>
        </div>
      </form>
    </section>
  );
}
