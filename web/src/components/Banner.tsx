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

interface Props {
  title: string;
  subtitle?: string;
  instituteLogo?: string;
  labLogos?: { src: string; alt: string }[];
}

export function Banner({ title, subtitle, instituteLogo, labLogos = [] }: Props) {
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
          alt=""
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
