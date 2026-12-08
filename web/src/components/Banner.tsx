import { HELP } from "../lib/help";
import { Tooltip } from "./Tooltip";

/**
 * The page banner.
 *
 * Geometry is clamped rather than fixed, because both fixed answers were
 * tried and both were wrong: 180px pushed content below the fold on a
 * laptop, 96px letterboxed a wide screen. The clamps in theme.css are a
 * share of the window with a floor and a ceiling.
 *
 * Below 900px the three columns stack instead of squeezing, which is the
 * one breakpoint in the whole design.
 *
 * The surface -- gradient, dot texture, the stacking that keeps the logos
 * above it -- is in theme.css under .veda-banner, because a texture needs a
 * pseudo-element and an inline style cannot carry one. That texture was in
 * the Streamlit banner and the first rebuild dropped it, which is most of
 * why the gradient read as flat here: a diagonal sweep across a box eight
 * times wider than it is tall moves very little per pixel, and the sheen is
 * what makes the movement legible.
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
 * draws them at 144px at the very most, and web/dist is tracked, so the
 * crest at its original 920x984 would land in the repository twice at
 * nearly a megabyte each time.
 */
const INSTITUTE_LOGO = "/logo.png";
const LAB_LOGOS = [
  { src: "/iel.png", alt: "Immuno Engineering Lab", help: HELP.banner.iel },
  { src: "/cxbl.png", alt: "CxBL", help: HELP.banner.cxbl },
];

/** One wordmark, so the home page and the step pages cannot drift apart. */
const TITLE = "VEDA";
const SUBTITLE = "Vaccine Epitope Discovery & Analysis";

/**
 * The masthead face.
 *
 * Both the Streamlit app and the first rebuild asked for Orbitron, and
 * neither ever loaded it -- there is no @font-face and no font link in
 * either tree, and Orbitron is not installed on the machine. So the
 * banner in every screenshot of the Streamlit version is the browser's
 * default serif, which is what the name on the banner is supposed to look
 * like: a heavy serif over the university crest, which is the register a
 * masthead wants. Naming the serif stack is what the screenshots actually
 * show; "Orbitron" in the stack was a font that was never there.
 *
 * The subtitle keeps Lato, which IS installed and IS what the screenshots
 * render -- the one line of the old banner that got the face it asked for.
 */
const TITLE_FACE = "'Noto Serif', Georgia, 'Times New Roman', serif";
const SUBTITLE_FACE = "Lato, 'Segoe UI', sans-serif";

interface Props {
  title?: string;
  subtitle?: string;
  instituteLogo?: string;
  instituteAlt?: string;
  labLogos?: { src: string; alt: string; help?: string }[];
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
        <Tooltip content={HELP.banner.crest} side="bottom">
        <img
          src={instituteLogo}
          alt={instituteAlt}
          style={{
            width: "var(--veda-logo-institute)",
            height: "var(--veda-logo-institute)",
            borderRadius: "50%",
            // contain inside a white disc, not cover. cover filled the
            // circle by cropping, and the crest is a ring of text around a
            // device: cropping it to a circle cuts the ring off. The disc
            // is also what the crest is drawn for -- it has no background
            // of its own, so on teal it was a tricolour smudge.
            objectFit: "contain",
            background: "#ffffff",
            padding: 4,
            boxShadow: "0 4px 15px rgb(0 0 0 / 0.28)",
            flexShrink: 0,
            position: "relative",
          }}
        />
        </Tooltip>
      )}

      <Tooltip content={HELP.banner.wordmark} side="bottom">
      <div
        tabIndex={0}
        className="veda-focus"
        style={{
          flex: "1 1 14rem",
          minWidth: 0,
          textAlign: "center",
          position: "relative",
          cursor: "help",
          borderRadius: "var(--veda-radius-row)",
        }}
      >
        <h1
          style={{
            margin: 0,
            fontFamily: TITLE_FACE,
            fontWeight: 900,
            fontSize: "clamp(1.45rem, 2.6vw, 3rem)",
            letterSpacing: "6px",
            color: "#ffffff",
            lineHeight: 1.05,
            textShadow: "0 4px 12px rgb(0 0 0 / 0.4)",
          }}
        >
          {title}
        </h1>

        {subtitle && (
          <>
            {/* The rule between the two lines. It fades at both ends
              * rather than stopping, so it reads as a flourish under the
              * name and not as a table border across the banner. */}
            <div
              aria-hidden="true"
              style={{
                height: 1,
                margin: "0.5rem auto",
                background:
                  "linear-gradient(90deg, rgb(255 255 255 / 0), "
                  + "rgb(255 255 255 / 0.55), rgb(255 255 255 / 0))",
              }}
            />
            <p
              style={{
                margin: 0,
                fontFamily: SUBTITLE_FACE,
                fontWeight: 500,
                fontSize: "clamp(0.8rem, 1.45vw, 1.75rem)",
                textTransform: "uppercase",
                letterSpacing: "1px",
                color: "#e0f2f1",
                lineHeight: 1.25,
                textShadow: "0 2px 4px rgb(0 0 0 / 0.2)",
              }}
            >
              {subtitle}
            </p>
          </>
        )}
      </div>
      </Tooltip>

      {labLogos.length > 0 && (
        <div
          style={{
            display: "flex",
            gap: "clamp(6px, 0.8vw, 12px)",
            flexShrink: 0,
            position: "relative",
          }}
        >
          {labLogos.map((logo) => (
            <Tooltip key={logo.src} content={logo.help} side="bottom">
            <img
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
                boxShadow: "0 4px 10px rgb(0 0 0 / 0.2)",
              }}
            />
            </Tooltip>
          ))}
        </div>
      )}
    </header>
  );
}
