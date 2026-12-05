# Fieldwork interface design research

Fieldwork uses the same HTML, CSS, and JavaScript in the laptop server, the macOS WKWebView, and the Pages demo. The primary workflows are starting and resuming a session, turning local evidence into a draft, and checking that evidence before approval. The visual review used fictional accounts and a disposable laptop workspace.

## Product references

| Reference | Observed pattern | Fieldwork treatment |
| --- | --- | --- |
| [Linear Triage](https://linear.app/docs/triage) and [Linear Peek](https://linear.app/docs/peek) | A quiet queue leaves room for an elevated inspector without losing the selected row. | Keep queue rows compact and group draft, evidence, and decision controls in one dialog. Escape restores the trigger. |
| [Raycast Notes](https://www.raycast.com/core-features/notes) | The editor gets the strongest reading surface. Auxiliary controls and keyboard hints sit close to their work. | Put presets, keyboard guidance, and actual request feedback next to the composer. |
| [Obsidian Web Clipper](https://obsidian.md/clipper) | The interactive example keeps source metadata distinct from the excerpt and stacks the inspector at phone width. | Separate vault provenance from excerpts. Retain a direct way back to the draft when inspecting a citation. |

The review inspected six first-party images and 24 headless public-site captures, including Obsidian's interactive clipper example. These captures represent public demos and product documentation.

## Styling and rendering tools

[Awesome CSS](https://github.com/awesome-css-group/awesome-css#readme) surfaced [Every Layout's sidebar](https://every-layout.dev/layouts/sidebar/#the-solution). Its minimum readable main column informed the desktop composition and stacked evidence layout. [Awesome Design Tools](https://github.com/goabstract/Awesome-Design-Tools#animation-tools) surfaced [Lottie](https://github.com/airbnb/lottie-web#html-player-installation) and [Rive](https://rive.app/docs/runtimes/web/web-js). The research also examined [Motion](https://motion.dev/docs/animate) and [WebKit's View Transitions](https://webkit.org/blog/15865/webkit-features-in-safari-18-0/#view-transitions). Those runtimes were evaluated through their public documentation.

Fieldwork uses short CSS and Web Animations transitions for presses, route changes, and review entry. Reduced-motion mode keeps the state labels and press feedback. The cover is a local Canvas drawing built from synthetic contour geometry. The semantically named navigation uses a small [Lucide](https://lucide.dev/icons/) subset. [Fraunces](https://github.com/google/fonts/tree/main/ofl/fraunces) carries page and draft titles and [Geist](https://github.com/vercel/geist-font) carries controls and reading text. The fonts, icon subset, and license texts ship with the application. The Pages and laptop asset lists serve the same relative resources.

## Verification

The review used headless Chromium at viewport widths from 320 to 1920 CSS pixels. Detached [WKWebView snapshots](https://developer.apple.com/documentation/webkit/wkwebview/takesnapshot(with:completionhandler:)) checked the laptop presentation using the real macOS engine with no visible windows. Browser checks exercised offline draft creation and download, source inspection and return, keyboard focus, and request success, failure, and retry. The app bundle smoke test exercised the session bridge with synthetic microphone input.
