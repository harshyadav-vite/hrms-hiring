import { FormControl, FormControlLabel, FormLabel, Radio, RadioGroup } from "@mui/material";
import { Controller, useFormContext, useWatch } from "react-hook-form";
import { TextField } from "@/shared/components/fields";
import { NOTE_MAX, URL_MAX, VENUE_MAX } from "../schemas";

export interface PlaceValues {
  mode: "in_person" | "virtual";
  venue: string;
  meetingUrl: string;
  candidateNote?: string;
}

/** In person (venue) or Virtual (a typed https:// meeting link, H03). Nothing is generated. */
export function PlaceFields({ withNote = false }: { withNote?: boolean }) {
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
        <TextField<PlaceValues> name="venue" label="Venue" required maxLength={VENUE_MAX} />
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
