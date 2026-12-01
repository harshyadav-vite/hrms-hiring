import { zodResolver } from "@hookform/resolvers/zod";
import { QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useForm, type DefaultValues, type Resolver } from "react-hook-form";
import { z } from "zod";
import { createQueryClient } from "@/app/queryClient";
import { server } from "@/test/msw";
import {
  AsyncSelectField,
  DateField,
  ExperienceField,
  MoneyField,
  PhoneField,
  SelectField,
  TextField,
  TimeField,
  focusFirstInvalid,
} from ".";

interface Values {
  name: string;
  dob: string;
  slot: string;
  ctc: number | null;
  phone: string;
  exp: { years: number; months: number } | null;
  kind: string;
  dept: string;
}

const empty: DefaultValues<Values> = {
  name: "",
  dob: "",
  slot: "",
  ctc: null,
  phone: "",
  exp: null,
  kind: "",
  dept: "",
};

function Harness(props: {
  defaults?: DefaultValues<Values>;
  resolver?: Resolver<Values>;
  onSubmit: (v: Values) => void;
  onInvalid?: () => void;
}) {
  const form = useForm<Values>({
    defaultValues: props.defaults ?? empty,
    ...(props.resolver ? { resolver: props.resolver } : {}),
  });
  return (
    <QueryClientProvider client={createQueryClient()}>
      <form
        onSubmit={(e) =>
          void form.handleSubmit(
            (v) => props.onSubmit(v),
            (errors) => {
              focusFirstInvalid(errors, form.setFocus);
              props.onInvalid?.();
            },
          )(e)
        }
        noValidate
      >
        <TextField<Values> control={form.control} name="name" label="Full name" required />
        <DateField<Values> control={form.control} name="dob" label="Date of birth" />
        <TimeField<Values> control={form.control} name="slot" label="Start time" />
        <MoneyField<Values> control={form.control} name="ctc" label="Current CTC" />
        <PhoneField<Values> control={form.control} name="phone" label="Mobile" />
        <ExperienceField<Values> control={form.control} name="exp" label="Experience" />
        <SelectField<Values>
          control={form.control}
          name="kind"
          label="Type"
          options={[
            { value: "ft", label: "Full-time" },
            { value: "pt", label: "Part-time" },
          ]}
        />
        <AsyncSelectField<Values>
          control={form.control}
          name="dept"
          label="Department"
          endpoint="/c/vdtc/masters/departments"
        />
        <button type="submit">Save</button>
        <button
          type="button"
          onClick={() => form.reset({ ...empty, name: "Reset", dob: "2000-01-05", ctc: 1200000 })}
        >
          Reset form
        </button>
      </form>
    </QueryClientProvider>
  );
}

describe("fields", () => {
  it("every field has a visible label and the hints show before submission", () => {
    render(<Harness onSubmit={() => undefined} />);
    for (const label of [
      "Full name",
      "Date of birth",
      "Start time",
      "Current CTC",
      "Mobile",
      "Type",
      "Department",
    ]) {
      expect(screen.getAllByLabelText(new RegExp(`^${label}`)).length).toBeGreaterThan(0);
    }
    expect(screen.getByRole("group", { name: /Experience/ })).toBeInTheDocument();
    expect(screen.getAllByText("DD-MM-YYYY").length).toBeGreaterThan(0);
    expect(screen.getByLabelText(/^Full name/)).toHaveAttribute("aria-required", "true");
  });

  it("DateField: types DD-MM-YYYY, emits ISO, reformats on blur, reports a bad date", async () => {
    const user = userEvent.setup();
    const seen: Values[] = [];
    render(<Harness onSubmit={(v) => seen.push(v)} defaults={{ ...empty, name: "A" }} />);
    const dob = screen.getByLabelText(/^Date of birth/);
    await user.type(dob, "5/1/2000");
    await user.tab();
    expect(dob).toHaveValue("05-01-2000");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[0]?.dob).toBe("2000-01-05"));

    await user.clear(dob);
    await user.type(dob, "31-02-2000");
    await user.tab();
    expect(await screen.findByText(/Enter a real date as DD-MM-YYYY/)).toBeInTheDocument();
    expect(dob).toHaveAttribute("aria-invalid", "true");
    expect(dob).toHaveAccessibleDescription(/Enter a real date/);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[1]?.dob).toBe(""));
  });

  it("DateField has a calendar button with a name", () => {
    render(<Harness onSubmit={() => undefined} />);
    expect(
      screen.getByRole("button", { name: "Open calendar for Date of birth" }),
    ).toBeInTheDocument();
  });

  it("TimeField: 12-hour in and out, 24-hour wire value", async () => {
    const user = userEvent.setup();
    const seen: Values[] = [];
    render(<Harness onSubmit={(v) => seen.push(v)} defaults={{ ...empty, name: "A" }} />);
    const slot = screen.getByLabelText(/^Start time/);
    await user.type(slot, "2:30pm");
    await user.tab();
    expect(slot).toHaveValue("02:30 PM");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[0]?.slot).toBe("14:30"));
  });

  it("MoneyField: digits while typing, Indian grouping after, integer value", async () => {
    const user = userEvent.setup();
    const seen: Values[] = [];
    render(<Harness onSubmit={(v) => seen.push(v)} defaults={{ ...empty, name: "A" }} />);
    const ctc = screen.getByLabelText(/^Current CTC/);
    await user.type(ctc, "600000");
    expect(ctc).toHaveValue("600000");
    await user.tab();
    expect(ctc).toHaveValue("6,00,000");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[0]?.ctc).toBe(600000));
  });

  it("MoneyField rejects decimals", async () => {
    const user = userEvent.setup();
    render(<Harness onSubmit={() => undefined} />);
    await user.type(screen.getByLabelText(/^Current CTC/), "5.5");
    await user.tab();
    expect(await screen.findByText("Enter whole rupees, digits only")).toBeInTheDocument();
  });

  it("PhoneField: +91 default, E.164 out, other codes, and a +number typed in the box", async () => {
    const user = userEvent.setup();
    const seen: Values[] = [];
    render(<Harness onSubmit={(v) => seen.push(v)} defaults={{ ...empty, name: "A" }} />);
    expect(screen.getByLabelText("Mobile country code")).toHaveValue("+91");
    const phone = screen.getByLabelText(/^Mobile$/);
    await user.type(phone, "98765 43210");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[0]?.phone).toBe("+919876543210"));

    await user.clear(phone);
    await user.type(phone, "+44 7911 123456");
    await waitFor(() => expect(screen.getByLabelText("Mobile country code")).toHaveValue("+44"));
    expect(phone).toHaveValue("7911123456");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[1]?.phone).toBe("+447911123456"));
  });

  it("PhoneField reports a short Indian number after blur", async () => {
    const user = userEvent.setup();
    render(<Harness onSubmit={() => undefined} />);
    await user.type(screen.getByLabelText(/^Mobile$/), "12345");
    await user.tab();
    expect(
      await screen.findByText("Enter a valid phone number for the chosen country"),
    ).toBeInTheDocument();
  });

  it("ExperienceField: years + months, months carry into years", async () => {
    const user = userEvent.setup();
    const seen: Values[] = [];
    render(<Harness onSubmit={(v) => seen.push(v)} defaults={{ ...empty, name: "A" }} />);
    await user.type(screen.getByLabelText("Experience, years"), "1");
    await user.type(screen.getByLabelText("Experience, months"), "14");
    await user.tab();
    expect(screen.getByLabelText("Experience, years")).toHaveValue("2");
    expect(screen.getByLabelText("Experience, months")).toHaveValue("2");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[0]?.exp).toEqual({ years: 2, months: 2 }));
  });

  it("SelectField emits the option value", async () => {
    const user = userEvent.setup();
    const seen: Values[] = [];
    render(<Harness onSubmit={(v) => seen.push(v)} defaults={{ ...empty, name: "A" }} />);
    await user.selectOptions(screen.getByLabelText(/^Type/), "pt");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[0]?.kind).toBe("pt"));
  });

  it("AsyncSelectField searches the endpoint and emits the id", async () => {
    const user = userEvent.setup();
    const searches: string[] = [];
    server.use(
      http.get("*/api/v1/c/vdtc/masters/departments", ({ request }) => {
        searches.push(new URL(request.url).searchParams.get("search") ?? "");
        return HttpResponse.json({
          results: [
            { id: "d1", name: "Audit" },
            { id: "d2", name: "Tax" },
          ],
        });
      }),
    );
    const seen: Values[] = [];
    render(<Harness onSubmit={(v) => seen.push(v)} defaults={{ ...empty, name: "A" }} />);
    const box = screen.getByLabelText(/^Department/);
    await user.click(box);
    await user.type(box, "Au");
    await waitFor(() => expect(searches).toContain("Au"));
    await user.click(await screen.findByRole("option", { name: "Audit" }));
    expect(box).toHaveValue("Audit");
    expect(searches).toContain("Au");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(seen[0]?.dept).toBe("d1"));
  });

  it("form.reset updates what every text-backed field shows", async () => {
    const user = userEvent.setup();
    render(<Harness onSubmit={() => undefined} />);
    await user.click(screen.getByRole("button", { name: "Reset form" }));
    expect(screen.getByLabelText(/^Date of birth/)).toHaveValue("05-01-2000");
    expect(screen.getByLabelText(/^Current CTC/)).toHaveValue("12,00,000");
    expect(screen.getByLabelText(/^Full name/)).toHaveValue("Reset");
  });
});

describe("errors and focus", () => {
  const schema = z.object({
    name: z.string().min(1, "Enter the full name"),
    dob: z.string().min(1, "Enter the date of birth"),
  });

  it("describes the error on the field, marks it invalid and focuses the first invalid field", async () => {
    const user = userEvent.setup();
    render(
      <Harness
        onSubmit={() => undefined}
        resolver={zodResolver(schema) as unknown as Resolver<Values>}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    const name = screen.getByLabelText(/^Full name/);
    expect(await screen.findByText("Enter the full name")).toBeInTheDocument();
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(name).toHaveAccessibleDescription("Enter the full name");
    await waitFor(() => expect(name).toHaveFocus());
  });

  it("focusFirstInvalid falls back to the first aria-invalid control", async () => {
    render(
      <div>
        <input aria-label="ok" />
        <input aria-label="bad" aria-invalid="true" />
      </div>,
    );
    act(() => focusFirstInvalid());
    await waitFor(() => expect(screen.getByLabelText("bad")).toHaveFocus());
  });
});
