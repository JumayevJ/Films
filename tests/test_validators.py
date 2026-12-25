import unittest
from datetime import datetime

from kinobot.validators import (
    normalize_link,
    parse_genres,
    validate_code,
    validate_non_empty_text,
    validate_year,
)


class ValidatorTests(unittest.TestCase):
    def test_validate_year_accepts_valid_bounds(self):
        self.assertEqual(validate_year("1888"), 1888)
        self.assertEqual(validate_year(2024), 2024)
        self.assertEqual(validate_year(str(datetime.now().year + 2)), datetime.now().year + 2)

    def test_validate_year_rejects_out_of_range_and_non_digits(self):
        for bad in ("1887", str(datetime.now().year + 3), "abc", "-2020", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_year(bad)

    def test_normalize_link_normalizes_tme_and_https(self):
        self.assertEqual(normalize_link("t.me/mychannel/12"), "https://t.me/mychannel/12")
        self.assertEqual(normalize_link("https://t.me/mychannel/12"), "https://t.me/mychannel/12")
        self.assertEqual(normalize_link("http://t.me/mychannel/12"), "https://t.me/mychannel/12")
        self.assertEqual(
            normalize_link("https://example.com/watch?v=1"),
            "https://example.com/watch?v=1",
        )

    def test_normalize_link_rejects_unsafe_or_broken_urls(self):
        for bad in (
            "",
            "just text",
            "javascript:alert(1)",
            "https://t.me/",
            "t.me/",
            "https://t.me/bad space",
            "ftp://example.com/file.mp4",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize_link(bad)

    def test_validate_code_accepts_clean_codes_and_rejects_invalid(self):
        self.assertEqual(validate_code(" 42 "), "42")
        self.assertEqual(validate_code("AVATAR_1"), "AVATAR_1")
        for bad in ("", "   ", "bad code", "a" * 21, "kod/1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_code(bad)

    def test_validate_non_empty_text(self):
        self.assertEqual(validate_non_empty_text("  Inception  ", "Sarlavha"), "Inception")
        with self.assertRaises(ValueError):
            validate_non_empty_text("   ", "Sarlavha")
        with self.assertRaises(ValueError):
            validate_non_empty_text("x" * 20, "Sarlavha", max_length=10)

    def test_parse_genres_splits_trims_and_deduplicates(self):
        self.assertEqual(
            parse_genres("Jangari, Fantastika / jangari, Drama"),
            ["Jangari", "Fantastika", "Drama"],
        )


if __name__ == "__main__":
    unittest.main()
