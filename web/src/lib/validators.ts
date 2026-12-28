import { z } from "zod";

const lowercaseStart = (label: string) =>
  z
    .string()
    .trim()
    .min(1, `${label} is required`)
    .refine((value) => !/^[A-Z](?:[a-z]+)?(?:\s|$)/.test(value), {
      message: `${label} must start lowercase, unless it is an acronym`,
    })
    .refine((value) => !value.endsWith("."), {
      message: `${label} must not end with a period`,
    });

const findFields = z.object({
  region: z.enum(["", "uae", "uk", "us"]),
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

export const findSchema = findFields;

// International copy uses the industry and one service line. Handoff and topic are not needed.
export const internationalFindSchema = findFields.extend({
  region: z.enum(["", "uae", "uk", "us"]).refine((value) => value !== "", "Choose a region"),
  industry: z
    .string()
    .trim()
    .min(1, "Industry is required")
    .refine((value) => value.split(/\s+/).length <= 3, "Industry must be 1 to 3 words"),
  trigger: lowercaseStart("Service or product").refine((value) => {
    const words = value.split(/\s+/).filter(Boolean);
    return words.length >= 2 && words.length <= 8;
  }, "Service or product must be 2 to 8 words"),
  handoff: z.string(),
  topic: z.string(),
});

export type FindValues = z.infer<typeof findSchema>;
