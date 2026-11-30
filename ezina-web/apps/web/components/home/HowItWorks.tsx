import { howItWorks } from "@/content/site";
import { SectionHeader } from "../SectionHeader";
import { JourneyTabs } from "./JourneyTabs";

/** "How Ezina works": buyer and farmer journeys behind a toggle. Compact enough to fit one screen on laptops. */
export function HowItWorks() {
  return (
    <section id="how-it-works" aria-labelledby="how-heading" className="border-y border-line bg-paper py-14 sm:py-16">
      <div className="container-page">
        <SectionHeader
          id="how-heading"
          eyebrow={howItWorks.eyebrow}
          title={howItWorks.heading}
          subtitle={howItWorks.intro}
        />
        <JourneyTabs journeys={howItWorks.journeys} label={howItWorks.tabsLabel} />
      </div>
    </section>
  );
}
