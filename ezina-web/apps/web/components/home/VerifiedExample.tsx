import { verification } from "@/content/site";
import { SectionHeader } from "../SectionHeader";
import { EvidenceCards } from "./EvidenceCards";

/**
 * "Verification" (#verification): an example opportunity linked to the example verification report it relies on,
 * as two static document-style cards. Compact enough to fit one screen on laptops.
 */
export function VerifiedExample() {
  return (
    <section
      id={verification.id}
      aria-labelledby="verification-heading"
      className="border-y border-line bg-[#f7f3ea] py-12 sm:py-14 lg:py-9"
    >
      <div className="container-page">
        <SectionHeader
          id="verification-heading"
          eyebrow={verification.eyebrow}
          title={verification.heading}
          subtitle={verification.intro}
        />
        <EvidenceCards />
      </div>
    </section>
  );
}
