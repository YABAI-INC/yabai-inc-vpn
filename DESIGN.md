# How the window looks and behaves

For everything in `immersionvpn/ui/`. The values themselves are in `ui/theme.py`; this says which to use when.
The app should feel calm and plain: one obvious next step, and honest words about what is known.

## Colour

Use the names in `theme.Colors`, never a new hex value in a view. Both `LIGHT` and `DARK` need every colour,
with a contrast of at least 4.5 for text. `test_window.py` checks that.

| Name | Means |
| --- | --- |
| `action` (yellow) | The one thing to press. At most one on a screen |
| `strong` | The same button several times, such as *Connect* on each server |
| `accent` (blue) | A link, or where the keyboard is |
| `good`, `warn`, `bad` | It works, it is unsure, it failed. Always with a word or sign, never colour alone |
| `danger` | Ends or deletes something |
| `muted` | Explains, and can be skipped |

The globe and the icon beside the clock have a few colours of their own, because they are pictures.

## Text

Inter, with the system's font for Chinese, Japanese and Korean. There are four sizes, and no others:

| Size | For |
| --- | --- |
| Normal, 9.5 pt (Mac 13) | Almost everything |
| 14 px | `cardTitle`, `choose`, the country box |
| 17 px | Only the star |
| 18 px, semibold | `title` and `status`, one for each view |

Emphasis is semibold (600) or `muted`. No italics, no capitals for whole words.

## Space and shape

- Between things that belong together 4 or 8, between rows 10 or 12, between groups 24.
- Inside cards 16 to 18, around a view 28 to 32.
- Some older places use 1, 2, 3, 5, 6 or 14. Leave them, but do not add more.
- Corners are 4 px. Cards have a line around them, and no shadow. No gradients.

## Parts

Take what `ui/widgets.py` has (`label`, `Flow`, `InfoButton`, `StepBox`, `CheckMenu`, `Spinner`, `Verdicts`)
before making something new. A button gets its look from its object name:

| Name | For |
| --- | --- |
| `choose` | The one main action |
| `primary` | The main action of a dialog or a card |
| none | Everything else |
| `danger` | *Disconnect*, *Delete* |
| `quiet`, `link`, `small` | Side matters |

A new look belongs in `theme.py`, not in `setStyleSheet` in a view.

## Every view needs

- **All its states:** empty, working, done, failed and not possible now. A failure says what to do next.
- **The keyboard:** everything can be reached and used with it, and one sees where it is.
- **A name for screen readers** (`setAccessibleName`) where a button only shows a sign.
- **Room for other languages:** German is longer, and some languages run from right to left. No fixed widths
  for text.
- **A window that keeps answering** while something takes time.
- **Still pictures when nothing happens.** Movement takes at most 420 ms and shows where something went.

## Words

Short and plain, as if explaining it to a friend. Say what is known and no more: *Likely works*, not *Works*,
until it was tried. Buttons say what they do (*Connect*, not *OK*). No exclamation marks.

## Before it is finished

Run `python -m pytest tests/screens.py` and look at the pictures in `build/screens`: is anything cut off,
overlapping or out of line, in light and dark, in German and Chinese? Compare with the pictures from before.
