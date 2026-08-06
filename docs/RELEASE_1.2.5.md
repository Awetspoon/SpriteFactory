Sprite Factory 1.2.5 refines batch editing, preview feedback, and public release hygiene while preserving the existing workspace, preset, export, and Web Sources workflows.

![Sprite Factory 1.2.5](sprite-factory-1.2.5-ui.png)

## Improved

- **Batch Rules** now presents only the controls relevant to the chosen edit source. Select **Apply one preset** to choose a compatible preset; other edit sources keep the panel focused on their own behavior.
- Batch configuration continues to run separately from the live workspace, so a queue setup does not change the selected asset or Final preview.
- Final preview rendering now runs away from the main interface and replaces older queued renders with the newest control state, keeping editing responsive during rapid adjustments.
- Preview, Batch, and Export share output-size limits, setting validation, and source profiling so the same asset rules are used throughout the application.

## Fixed

- Older Final-preview jobs can no longer overwrite a newer edit after a rapid control change or asset switch.
- Workspace changes are tracked for safer session recovery after an interrupted editing session.
- Preset-catalog refresh problems are now recorded in the application log instead of being silently ignored.
- Windows package metadata and the taskbar application identity now use the public Sprite Factory product name.

## Documentation

- Updated the README, release checklist, project structure notes, and current application screenshot.
- Removed obsolete internal planning and audit files from the public repository.

## Download

Download `SpriteFactory-v1.2.5-win64.exe` from the Assets section below. It runs on 64-bit Windows 10 or Windows 11 and does not require Python.

Windows may show a SmartScreen warning because this community release is not code-signed. Only continue if the file came from the official `Awetspoon/SpriteFactory` release page.
