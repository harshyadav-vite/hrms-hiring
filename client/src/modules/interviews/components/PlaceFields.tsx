import {
  Autocomplete,
  FormControl,
  FormControlLabel,
  FormLabel,
  OutlinedInput,
  Radio,
  RadioGroup,
} from "@mui/material";
import { Controller, useController, useFormContext, useWatch } from "react-hook-form";
import { useVenueOptions, venueText, type VenueOption } from "@/api/hooks/masterLists";
import { FieldShell, TextField } from "@/shared/components/fields";
import { NOTE_MAX, URL_MAX, VENUE_MAX } from "../schemas";

export interface PlaceValues {
  mode: "in_person" | "virtual";
  venue: string;
  meetingUrl: string;
  candidateNote?: string;
}

/**
 * The Venue field: type anything, or pick a company location that has an address from the
 * suggestions. A pick copies "Name: address" into the text (a snapshot, at most VENUE_MAX), so the
 * interview never changes when the Locations master is edited later.
 */
function VenueField({ company }: { company: string }) {
  const { control } = useFormContext<PlaceValues>();
  const { field, fieldState } = useController({ name: "venue", control });
  const venues = useVenueOptions(company);
  const error = fieldState.error?.message;
  const text = field.value ?? "";
  return (
    <FieldShell
      label="Venue"
      required
      error={error}
      hint={
        venues.data && venues.data.length > 0
          ? "Pick a saved location or type the address."
          : undefined
      }
    >
      {(a11y) => (
        <Autocomplete<VenueOption, false, false, true>
          freeSolo
          id={a11y.id}
          options={venues.data ?? []}
          value={null}
          inputValue={text}
          getOptionLabel={(o) => (typeof o === "string" ? o : venueText(o))}
          filterOptions={(all, state) => {
            const q = state.inputValue.trim().toLowerCase();
            return q ? all.filter((o) => venueText(o).toLowerCase().includes(q)) : all;
          }}
          onInputChange={(_e, next, reason) => {
            if (reason === "input" || reason === "clear") field.onChange(next);
          }}
          onChange={(_e, picked) => {
            if (picked && typeof picked !== "string") field.onChange(venueText(picked));
          }}
          onBlur={field.onBlur}
          renderInput={(params) => (
            <OutlinedInput
              ref={params.slotProps.input.ref}
              inputRef={field.ref}
              error={Boolean(error)}
              fullWidth
              endAdornment={params.slotProps.input.endAdornment}
              inputProps={{
                ...params.slotProps.htmlInput,
                maxLength: VENUE_MAX,
                "aria-describedby": a11y["aria-describedby"],
                "aria-invalid": a11y["aria-invalid"],
                "aria-required": a11y["aria-required"],
              }}
              className={params.slotProps.input.className}
              onMouseDown={params.slotProps.input.onMouseDown}
            />
          )}
        />
      )}
    </FieldShell>
  );
}

/** In person (venue) or Virtual (a typed https:// meeting link, H03). Nothing is generated. */
export function PlaceFields({
  company,
  withNote = false,
}: {
  company: string;
  withNote?: boolean;
}) {
  const { control } = useFormContext<PlaceValues>();
  const mode = useWatch({ control, name: "mode" });
  return (
    <>
      <Controller
        control={control}
        name="mode"
        render={({ field }) => (
          <FormControl>
            <FormLabel id="interview-mode-label">Mode</FormLabel>
            <RadioGroup
              row
              aria-labelledby="interview-mode-label"
              value={field.value}
              onChange={(e) => field.onChange(e.target.value)}
            >
              <FormControlLabel value="in_person" control={<Radio />} label="In person" />
              <FormControlLabel value="virtual" control={<Radio />} label="Virtual" />
            </RadioGroup>
          </FormControl>
        )}
      />
      {mode === "in_person" ? (
        <VenueField company={company} />
      ) : (
        <TextField<PlaceValues>
          name="meetingUrl"
          label="Meeting link"
          required
          type="url"
          maxLength={URL_MAX}
          placeholder="https://"
          hint="Paste the link from your meeting tool. It must start with https://"
        />
      )}
      {withNote ? (
        <TextField<PlaceValues>
          name="candidateNote"
          label="Note for the candidate (optional)"
          multiline
          rows={2}
          maxLength={NOTE_MAX}
          hint="Shown in the email and on the candidate's status page."
        />
      ) : null}
    </>
  );
}
