import { z } from "zod";

const lowercaseStart = (label: string) =>
  z
    .string()
    .trim()
    .min(1, `${label} is required`)
    .refine((value) => !value[0] || value[0] === value[0].toLowerCase(), {
      message: `${label} must start lowercase`,
    })
    .refine((value) => !value.endsWith("."), {
      message: `${label} must not end with a period`,
    });

export const findSchema = z.object({
  company: z.string().trim().min(1, "Company name is required"),
  website: z.string().trim().url("Website URL must be a valid URL"),
  firstName: z.string().trim().min(1, "Contact first name is required"),
  email: z.string().trim().email("Contact email is invalid"),
  sourceTier: z.enum([
    "site_md_ceo",
    "site_named_shared",
    "site_general_with_name",
    "directory_flagged",
  ]),
  industry: z.string().trim().min(1),
  trigger: lowercaseStart("Verified Trigger"),
  handoff: lowercaseStart("Workflow Handoff"),
  topic: z
    .string()
    .trim()
    .refine((value) => value === value.toLowerCase(), "Topic must be lowercase")
    .refine((value) => {
      const words = value.split(/\s+/).filter(Boolean);
      return words.length >= 2 && words.length <= 3;
    }, "Topic must be 2 or 3 words")
    .refine((value) => !value.endsWith("."), "Topic must not end with a period"),
  notes: z.string().trim(),
  overrideDirectory: z.boolean(),
});

export const sendConfirmSchema = z.object({
  phrase: z.literal("SEND"),
  confirm: z.literal(true),
  dry_run: z.literal(false),
});

export type FindValues = z.infer<typeof findSchema>;
