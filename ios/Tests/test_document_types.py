"""Check the Files document associations in the iOS bundle."""
from pathlib import Path
import plistlib
import unittest


class DocumentTypeChecks(unittest.TestCase):
    def test_font_picker_accepts_provider_data_and_imports_a_copy(self):
        app = Path(__file__).resolve().parents[1] / "App"
        view = (app / "GameDisplayScaleView.swift").read_text().split("struct CustomFontSettingsView:", 1)[1]
        self.assertIn("FolderPicker(contentTypes: [.font, .data], asCopy: true)", view)
        self.assertIn("try store.importFont(from: url)", view)
        picker = (app / "LauncherView.swift").read_text().split("struct FolderPicker:", 1)[1]
        self.assertIn("var asCopy = false", picker)
        self.assertIn("forOpeningContentTypes: contentTypes, asCopy: asCopy", picker)

    def test_rar_is_recognized_as_an_openable_archive(self):
        with (Path(__file__).resolve().parents[1] / "App" / "Info.plist").open("rb") as source:
            plist = plistlib.load(source)
        rar = "com.rarlab.rar-archive"
        declaration = next(item for item in plist["UTImportedTypeDeclarations"]
                           if item["UTTypeIdentifier"] == rar)
        self.assertIn("public.data", declaration["UTTypeConformsTo"])
        self.assertIn("public.archive", declaration["UTTypeConformsTo"])
        self.assertEqual(declaration["UTTypeTagSpecification"]["public.filename-extension"], "rar")
        self.assertTrue(any(rar in item["LSItemContentTypes"] for item in plist["CFBundleDocumentTypes"]))
        self.assertTrue(plist["LSSupportsOpeningDocumentsInPlace"])

    def test_pc98_disk_images_are_declared(self):
        with (Path(__file__).resolve().parents[1] / "App" / "Info.plist").open("rb") as source:
            plist = plistlib.load(source)
        for ext, uti in (
            ("fdi", "io.github.alicehub.pc98-fdi"),
            ("hdm", "io.github.alicehub.pc98-hdm"),
            ("hdi", "io.github.alicehub.pc98-hdi"),
        ):
            declaration = next(item for item in plist["UTImportedTypeDeclarations"]
                               if item["UTTypeIdentifier"] == uti)
            self.assertIn("public.data", declaration["UTTypeConformsTo"])
            self.assertIn("public.disk-image", declaration["UTTypeConformsTo"])
            self.assertEqual(declaration["UTTypeTagSpecification"]["public.filename-extension"], ext)
            self.assertTrue(any(uti in item["LSItemContentTypes"] for item in plist["CFBundleDocumentTypes"]))

    def test_promotion_high_refresh_rate_is_enabled_on_iphone(self):
        with (Path(__file__).resolve().parents[1] / "App" / "Info.plist").open("rb") as source:
            plist = plistlib.load(source)
        self.assertTrue(plist.get("CADisableMinimumFrameDurationOnPhone"))
