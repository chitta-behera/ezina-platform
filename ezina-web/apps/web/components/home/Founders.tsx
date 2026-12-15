import { founders, isTodo } from "@/content/site";
import { SectionHeader } from "../SectionHeader";
import { ExternalLink } from "../ExternalLink";

/**
 * About Ezina (#about, nav "About"): the mission (H2 + paragraph, max ~720px wide), then "Meet the founders" (H3)
 * and the founder cards (names are H4 under it).
 */
export function Founders() {
  return (
    <section id="about" aria-labelledby="about-heading" className="border-y border-line bg-paper py-16 sm:py-20">
      <div className="container-page">
        <div className="max-w-[720px]">
          <SectionHeader id="about-heading" eyebrow={founders.eyebrow} title={founders.heading} subtitle={founders.mission} />
        </div>

        <div className="mt-12 sm:mt-16">
          <h3 className="font-display text-[22px] font-bold leading-snug text-navy-deep sm:text-[26px]">{founders.foundersHeading}</h3>
          <p className="mt-2 max-w-[720px] text-[16px] text-muted sm:text-[17px]">{founders.foundersIntro}</p>

          <ul className="mt-8 grid max-w-[880px] gap-6 md:grid-cols-2">
            {founders.people.map((p) => (
              <li key={p.name} className="flex flex-col rounded-[14px] border border-line bg-cream p-6">
                <picture>
                  <source srcSet={`${p.photo}.webp`} type="image/webp" />
                  <img
                    src={`${p.photo}.jpg`}
                    alt={`${p.name}, ${p.role}, Ezina`}
                    width={112}
                    height={112}
                    loading="lazy"
                    decoding="async"
                    className="h-28 w-28 rounded-full object-cover ring-4 ring-paper"
                  />
                </picture>
                <h4 className="mt-4 font-display text-xl font-bold text-navy-deep">{p.name}</h4>
                <p className="text-[14px] font-bold uppercase tracking-[0.12em] text-orange-ink">{p.role}</p>
                <p className="mt-3 flex-1 text-[15.5px] text-muted">{p.bio}</p>
                <p className="mt-4 text-[15px] font-semibold">
                  {isTodo(p.linkedin) ? (
                    <span className="text-muted">LinkedIn: {p.linkedin}</span>
                  ) : (
                    <ExternalLink
                      href={p.linkedin}
                      aria-label={`${p.name} ${founders.linkedinAria}`}
                      className="inline-flex items-center gap-2 text-navy underline underline-offset-4 hover:text-orange-ink"
                    >
                      <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="currentColor" className="shrink-0 text-[#0a66c2]">
                        <path d="M4.98 3.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5zM3 9.75h4v11.5H3zM9.5 9.75h3.8v1.6h.06c.53-1 1.83-2.05 3.77-2.05 4.03 0 4.77 2.6 4.77 6v5.95h-4v-5.27c0-1.26-.02-2.88-1.76-2.88-1.76 0-2.03 1.37-2.03 2.79v5.36h-4z" />
                      </svg>
                      {founders.linkedinLabel}
                    </ExternalLink>
                  )}
                </p>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
