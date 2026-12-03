# Sprite Factory

Sprite Factory is a Windows app for sprites, icons, animated GIFs, and other image assets. Import your own collection or use Web Sources to find images on web pages. Both workflows use the same Workspace, where you can compare edits and export one file or a batch.

## Download

[Download Sprite Factory for Windows](https://github.com/Awetspoon/SpriteFactory/releases/download/v1.2.6/SpriteFactory-v1.2.6-win64.exe) for 64-bit Windows 10 or 11. Open the downloaded executable. There is no installer or separate Python setup. Windows may show a first-launch warning because the app is unsigned.

Current release: **v1.2.6**. [What changed](docs/RELEASE_1.2.6.md).

![Sprite Factory showing the Current and Final previews](docs/sprite-factory-1.2.6-ui.png)

## Edit and export your own sprites

1. Use **File > Add Files** or **Add Folder** to import an image or collection. You can also import images from a ZIP archive.
2. Select an asset. **Current** shows the source and **Final** shows your edits. Choose a preset or adjust size, colour, or transparency yourself.
3. Choose **Export** to save one asset. For a collection, use **Batch Manager** to choose the edits, output format, and destination together.

Sprite Factory exports PNG, WEBP, JPG, GIF, ICO, TIFF, and BMP. Image editing runs on your PC.

## Download sprites with Web Sources

1. Open **Web Sources** on the left. Paste one page URL per line and click **Scan Pages**.
2. In **Found Files**, filter by file type or name if needed. Select the images you want, or choose **More > Select All Visible Files** to select the filtered batch.
3. Click **Download Selected** to import those images into your **Workspace**.
4. Use **Batch Manager** to edit or export the imported images together.

For sites you use regularly, save pages in **Saved Library**. Use **Find Linked Pages** if you have an index page and want to choose which linked pages to scan. Sprite Factory can download the files it finds on the pages you scan. Some sites hide images behind scripts or block requests. Only download files you are allowed to use.

## More help

[Help and troubleshooting](docs/TROUBLESHOOTING.md) ? [Web Sources guide](docs/WEB_SOURCES_README.md) ? [Project structure](docs/PROJECT_STRUCTURE.md) ? [Build and release checklist](docs/RELEASE_CHECKLIST.md) ? [MIT license](LICENSE)
