/**
 * The page banner.
 *
 * Geometry is clamped rather than fixed, because both fixed answers were
 * tried and both were wrong: 180px pushed content below the fold on a
 * laptop, 96px letterboxed a wide screen. clamp(88px, 7.2vw, 172px) is a
 * share of the window with floor and ceiling.
 *
 * Below 900px the three columns stack instead of squeezing, which is the
 * one breakpoint in the whole design.
 *
 * Lab badges use object-fit: contain, the fix Part II §25 asks for. The
 * Streamlit version let them fill, which cropped the wordmarks.
 */

/**
 * The product's own marks, and the reason they are defaults rather than
 * required props: the first version took them as props, both call sites
 * omitted them, and the banner shipped with no institute crest and no lab
 * badges at all. Forgetting is the likely case, so forgetting is what the
 * defaults have to cover. Pass the props to override -- a screenshot of
 * another deployment, say -- not to get the ordinary thing.
 *
 * Served from web/public, downscaled to 256px on the long edge: the banner
 * draws them at 108px at the very most, and web/dist is tracked, so the
 * crest at its original 920x984 would land in the repository twice at
 * nearly a megabyte each time.
 */
const INSTITUTE_LOGO = "/logo.png";
const LAB_LOGOS = [
  { src: "/iel.png", alt: "Immuno Engineering Lab" },
  { src: "/cxbl.png", alt: "CxBL" },
];

/** One wordmark, so the home page and the step pages cannot drift apart. */
const TITLE = "VEDA";
const SUBTITLE = "Vaccine Epitope Discovery & Analysis";

interface Props {
  title?: string;
  subtitle?: string;
  instituteLogo?: string;
  instituteAlt?: string;
  labLogos?: { src: string; alt: string }[];
}

export function Banner({
  title = TITLE,
  subtitle = SUBTITLE,
  instituteLogo = INSTITUTE_LOGO,
  instituteAlt = "Gujarat Biotechnology University",
  labLogos = LAB_LOGOS,
}: Props = {}) {
  return (
    <header
      style={{
        minHeight: "var(--veda-banner-h)",
        background: "var(--veda-grad-banner)",
        borderRadius: "var(--veda-radius)",
        boxShadow: "var(--veda-shadow-banner)",
        padding: "clamp(0.75rem, 1.6vw, 1.4rem) clamp(1rem, 2vw, 1.8rem)",
        display: "flex",
        alignItems: "center",
        gap: "clamp(0.75rem, 1.8vw, 1.75rem)",
        flexWrap: "wrap",
      }}
      className="veda-banner"
    >
      {instituteLogo && (
        <img
          src={instituteLogo}
          alt={instituteAlt}
          style={{
            width: "var(--veda-logo-institute)",
            height: "var(--veda-logo-institute)",
            borderRadius: "50%",
            objectFit: "cover",
            flexShrink: 0,
          }}
        />
      )}

      <div style={{ flex: "1 1 14rem", minWidth: 0 }}>
        <h1
          style={{
            margin: 0,
            fontFamily: "Orbitron, 'Segoe UI', sans-serif",
            fontWeight: 900,
            fontSize: "clamp(1.05rem, 1.9vw, 2.45rem)",
            letterSpacing: "4px",
            color: "#ffffff",
            lineHeight: 1.1,
          }}
        >
          {title}
        </h1>
        {subtitle && (
          <p
            style={{
              margin: "0.35rem 0 0",
              fontFamily: "Lato, 'Segoe UI', sans-serif",
              fontWeight: 500,
              fontSize: "clamp(0.8rem, 1.45vw, 1.75rem)",
              textTransform: "uppercase",
              letterSpacing: "0.5px",
              color: "#e0f2f1",
              lineHeight: 1.25,
            }}
          >
            {subtitle}
          </p>
        )}
      </div>

      {labLogos.length > 0 && (
        <div
          style={{
            display: "flex",
            gap: "clamp(6px, 0.8vw, 12px)",
            flexShrink: 0,
          }}
        >
          {labLogos.map((logo) => (
            <img
              key={logo.src}
              src={logo.src}
              alt={logo.alt}
              style={{
                width: "var(--veda-logo-lab)",
                height: "var(--veda-logo-lab)",
                borderRadius: 12,
                // contain, not cover: cover cropped the wordmarks.
                objectFit: "contain",
                background: "rgb(255 255 255 / 0.12)",
                padding: 4,
              }}
            />
          ))}
        </div>
      )}
    </header>
  );
}
