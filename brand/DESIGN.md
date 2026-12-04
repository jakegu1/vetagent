# VetAgent interface design

VetAgent presents token evidence to people and agents before a decision. Make the
scope of a check, its result, and unavailable evidence readable at a glance.
Use the [brand guide](BRAND.md), [tokens](tokens.json) and [asset manifest](manifest.json)
alongside the existing home, documentation and tool-page components.

## Color and risk

Choose semantic roles for page background, panel, text, secondary text, border,
link, primary action, focus and each risk state. Use the theme's foreground for
body text. Reserve the brightest Mint for the mark or a small area of emphasis.
Dark text on a Mint control and a dark accent link on a light surface preserve
legibility. The dark theme uses light text on subdued dark surfaces. Follow the
system color preference in the website and use the matching logo background.

| Meaning | Visible treatment |
| --- | --- |
| Brand or navigation | A brand asset, link label or explicit action verb. |
| Low, medium, high | Print the risk level in text beside the relevant evidence. Use the corresponding status color as reinforcement. |
| Unknown, unavailable, unpriced | Name the unavailable check or estimate and its consequence. Keep the existing next step when one exists. |
| Loading, empty, error | Describe what is happening, what was found or what failed. Use an accessible status message for an asynchronous result. |

Never use the Mint Gate, a brand-green dot, a positive-colored price change or an
unscoped sell simulation as a safety verdict. A successful request can return
high risk or unknown.

## Type, structure and interaction

- Use the system-friendly body and display stacks from the tokens. The outlined
  nameplate travels as artwork. Reserve monospace for addresses, code and numeric
  comparisons. Show units, timestamps and the scope of evidence alongside values.
- Keep one descriptive H1. On the homepage its fluid size fits a narrow viewport.
  Use H2 for sections, H3 for tasks and a smaller secondary style for provenance.
  Keep qualifiers as readable as the number they qualify.
- Keep the centered reading column in documentation and the wider existing
  container for forms and evidence tables. Use the spacing scale for grouping,
  gutters and panel padding. Use small radii for controls and code, medium radii
  for panels, and pills only for short labels.
- Reuse the shared page shell, navigation, footer, forms and result styles before
  introducing a component. Make primary actions buttons, navigation links and
  the keyboard focus ring visible. Retain a clear hover state and a distinct
  disabled state. A disabled action must remain inoperable with a keyboard.
- Stack inputs and wrap navigation on narrow screens. Allow contract addresses
  to wrap and code blocks to scroll locally. Data tables can use a local scroll
  region. Keep the page itself usable at 390 CSS pixels and below.
- Prefer text and native controls. Treat decorative icons as hidden from assistive
  technology. Give icon-only actions a name. Check control boundaries and focus
  for 3:1 contrast, normal text for 4.5:1 and large text for 3:1. Keep visible
  labels on all risk levels and honor reduced-motion preferences.
- For charts, differentiate series with labels and shapes or line patterns.
  Provide units, source, time range and an accessible numeric summary. Preserve
  gaps in evidence in both the chart and its summary.
- Use vector logos and appropriately sized icons. Specify image dimensions to
  prevent layout shifts. Share-card bitmaps belong in metadata. Avoid adding a
  font download, JavaScript theme switch or rendering dependency to display the brand.

## Review a change

Run the [brand check](../DEVELOPMENT.md#brand-and-interface-changes). Inspect
the touched view in light and dark modes, on a phone-sized and desktop viewport,
with keyboard focus and a long evidence value. For a release, inspect actual
HTTP image types, dimensions, logo legibility and link previews as well as the
implementation. Directory caches and platform-hosted uploads require their own
readback.
