# DESIGN.md — Planificación de pienso (BI del granjero)

Reference: the `oura` analysis from the awesome-design-md library (warm paper, earth palette, light editorial
serif over a quiet sans), adapted to a pig-feed planning tool. Proprietary fonts swapped for open ones.

## Feel
Human and calm: it reads like a farm notebook, not a control room. Sentences before numbers, numbers before
charts. One warm canvas, generous radii, no glow, no gradients.

## Color (light / dark)
| Role | Light | Dark |
|---|---|---|
| Canvas (paper) | `#f6f1e7` | `#1b1916` |
| Surface (card) | `#fffdf9` | `#26221d` |
| Ink | `#2b2722` | `#efe8dc` |
| Soft ink | `#6e675c` | `#a89f90` |
| Hairline | `#e3dccf` | `#3a342c` |
| Olive (consumed / good) | `#4a7a2c` | `#78a346` |
| Ochre (planned / reference) | `#c99a45` | `#946521` |
| Clay (warning) | `#b5532f` | `#e0805a` |
Chart pair validated with the dataviz validator (CVD and normal-vision separation pass); the ochre sits under
3:1 on the surface, so every chart carries visible labels or a table.

## Type
- Display / headings: **Newsreader** 300–400 (stand-in for Editorial New). Titles are sentences.
- Body / UI / numbers: **Hanken Grotesk** 400–600 (stand-in for Akkurat), tabular figures.

## Shape
Cards radius 20px, pills fully round, hairline borders, no shadows.

## Do
- Open with a plain-language summary of the day.
- Name things the way a farmer says them ("lo que falta", "lo que cabe hoy").
- Status always as words plus icon, never color alone.
## Don't
- Uppercase eyebrows, mono labels, neon accents, gradient washes.
