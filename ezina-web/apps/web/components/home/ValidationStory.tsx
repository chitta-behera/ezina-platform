// Not in use. Re-enable when we have a real case study.
// (Removed from the home page on 2026-11-30. To re-enable: render <ValidationStory content={...} /> in app/page.tsx
// with a real case study in the `ValidationStoryContent` shape, and add the content back to content/site.ts.)
import { StoryShowcase, type ValidationStoryContent } from "./StoryShowcase";

/**
 * Validation story: a labelled scenario as a stepper (card on the right), plus the real validation evidence line.
 * Fills one screen below the 72px sticky header and centres its content.
 */
export function ValidationStory({ content }: { content: ValidationStoryContent }) {
  return (
    <section
      id="validation-story"
      aria-labelledby="story-heading"
      className="relative flex min-h-[calc(100svh-72px)] items-center overflow-hidden py-6 sm:py-10 lg:py-12"
    >
      <div className="container-page">
        <StoryShowcase content={content} />
      </div>
    </section>
  );
}
