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
  // The dark-background variant of the lab's mark, of the two the lab
  // supplies. The banner is teal: the light variant's navy letters sink
  // into it, and the dark variant's white ones match the IEL mark beside
  // it. Alpha-cropped and downscaled to 288px like the others.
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
 * Noto Serif Display leads the stack, and it is the same family one cut
 * further on: a display cut has thinner hairlines and sharper, finer
 * serifs than the text cut, because it is drawn to be set large. At the
 * size this name is set, the text cut reads slightly blunt and overweight
 * -- the contrast it carries is the contrast a paragraph needs, not a
 * masthead. It is installed on this machine, so no font is fetched; Noto
 * Serif behind it is the same letterforms if it ever is not.
 *
 * Weight 700, not 900: this family ships Regular and Bold only, so 900
 * asks the browser to synthesise the difference, and a smeared outline at
 * 68px is worse than the real Bold.
 *
 * The subtitle keeps Lato, which IS installed and IS what the screenshots
 * render -- the one line of the old banner that got the face it asked for.
 */
const TITLE_FACE =
  "'Noto Serif Display', 'Noto Serif', Georgia, 'Times New Roman', serif";
const SUBTITLE_FACE = "Lato, 'Segoe UI', sans-serif";

/**
 * Tracking, and the indent that pays for it.
 *
 * Letter-spacing is added *after* every letter, the last one included, so
 * a centred line carries half a letter's worth of empty space on its
 * right and sits visibly left of the axis it is meant to be on. The crest
 * and the lab marks flank it, which is exactly the arrangement that makes
 * the drift obvious. An indent of the same size puts it back.
 */
const TITLE_TRACKING = "0.17em";
const SUBTITLE_TRACKING = "0.12em";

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
            fontWeight: 700,
            fontSize: "clamp(2.1rem, 4.2vw, 4.25rem)",
            letterSpacing: TITLE_TRACKING,
            textIndent: TITLE_TRACKING,
            color: "#ffffff",
            lineHeight: 1.02,
            // Two shadows, not one. The tight dark pass is what holds the
            // hairlines of a display cut against the lighter end of the
            // gradient; the wide soft pass is the lift off the surface.
            textShadow:
              "0 1px 2px rgb(0 0 0 / 0.35), 0 6px 20px rgb(0 0 0 / 0.38)",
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
                margin: "0.62rem auto",
                background:
                  "linear-gradient(90deg, rgb(255 255 255 / 0), "
                  + "rgb(255 255 255 / 0.55), rgb(255 255 255 / 0))",
              }}
            />
            <p
              style={{
                margin: 0,
                fontFamily: SUBTITLE_FACE,
                fontWeight: 600,
                // Capped below the name's own ceiling on purpose. The
                // ratio is what says which line is the title: at the old
                // 1.75rem against a 3rem name the two lines were close
                // enough in size to read as one block of shouting.
                fontSize: "clamp(0.95rem, 1.75vw, 1.6rem)",
                textTransform: "uppercase",
                letterSpacing: SUBTITLE_TRACKING,
                textIndent: SUBTITLE_TRACKING,
                color: "#e0f2f1",
                lineHeight: 1.3,
                textShadow: "0 2px 5px rgb(0 0 0 / 0.25)",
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
