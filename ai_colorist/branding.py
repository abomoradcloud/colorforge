"""Brand identity, author credits and profile facts for Abomorad ColorForge.

The profile details are an English summary of Ahmed Wael's public portfolio at
https://ahmedmediaworkx.me (profile reviewed December 2026).  They power the
in-app About dialog, the README, and the EXE version information.  Nothing
here performs network access: the facts are static constants.
"""

from __future__ import annotations

from ai_colorist.utils.config import (
    APP_AUTHOR,
    APP_COMPANY,
    APP_EMAIL,
    APP_NAME,
    APP_SHORT_NAME,
    APP_WEBSITE,
    APP_WEBSITE_DISPLAY,
    APP_VERSION,
)

AUTHOR_NAME = "Ahmed Wael"
AUTHOR_ALIAS = "Abomorad"
AUTHOR = APP_AUTHOR
ROLE = "Video Editor & Media Producer"
COMPANY = APP_COMPANY
COMPANY_SUBTITLE = "Visual Production & Cinematic Editing"
LOCATION = "Egypt \u00b7 available for projects across Egypt, the Gulf and worldwide"
EXPERIENCE_YEARS = "8+"

TAGLINE = (
    "Video editor with 8+ years of experience crafting commercials, YouTube videos "
    "and reels with a cinematic finish and pacing that holds attention and turns "
    "viewers into clients."
)

BIO = (
    "Ahmed Wael (Abomorad) is a video editor and the founder of AhmedMediaWorkx, a "
    "visual production studio. Over 8+ years of hands-on work with brands and content "
    "creators in Egypt and the Gulf, he has specialised in turning raw footage into "
    "commercials, YouTube videos and reels that capture viewers from the very first "
    "second. His work balances editing rhythm, cinematic colour grading, clean sound "
    "engineering and motion graphics so the audience lives the story."
)

HIGHLIGHTS: tuple[tuple[str, str], ...] = (
    (
        "Cinematic pacing & visual storytelling",
        "8+ years building hooks in the first 3 seconds and tuning edit speed to lift watch time.",
    ),
    (
        "Sound engineering & sound design",
        "Clean mixes with transitions, SFX and risers timed to every frame on the timeline.",
    ),
    (
        "Professional cinematic colour grading",
        "Colour gradients in DaVinci Resolve that elevate the brand and unify the video's identity.",
    ),
    (
        "Motion graphics & typography",
        "Custom animated titles and transitions in After Effects that explain ideas clearly and fast.",
    ),
)

STATS: tuple[tuple[str, str], ...] = (
    ("8+", "Years of cinematic editing"),
    ("240+", "Projects delivered"),
    ("92%", "Client retention"),
    ("2.8x", "Average results lift"),
)

SERVICES: tuple[str, ...] = (
    "Video Editing",
    "Reels & Shorts",
    "Motion Graphics",
    "Color Grading",
)

TOOLS: tuple[str, ...] = (
    "DaVinci Resolve",
    "Adobe Premiere Pro",
    "After Effects",
    "Adobe Audition",
)

SOCIALS: tuple[tuple[str, str], ...] = (
    ("YouTube", "https://www.youtube.com/@ahmedmediaworkx"),
    ("Instagram", "https://www.instagram.com/ahmed.visualgrowth"),
    ("TikTok", "https://www.tiktok.com/@ahmedmediaworkx"),
    ("LinkedIn", "https://www.linkedin.com/in/ahmedmediaworkx/"),
)

WHATSAPP_DISPLAY = "+20 112 876 3737"
WHATSAPP_URL = "https://wa.me/201128763737"
PROFILE_SOURCE = "Profile details summarised from ahmedmediaworkx.me (reviewed December 2026)."

THIRD_PARTY_CREDITS: tuple[tuple[str, str], ...] = (
    ("Python", "PSF License"),
    ("NumPy", "BSD-3-Clause"),
    ("Pillow", "MIT-CMU"),
    ("CustomTkinter", "MIT"),
    ("imageio-ffmpeg / FFmpeg", "BSD / LGPL/GPL (bundled static build)"),
)

__all__ = [
    "APP_AUTHOR",
    "APP_COMPANY",
    "APP_EMAIL",
    "APP_NAME",
    "APP_SHORT_NAME",
    "APP_VERSION",
    "APP_WEBSITE",
    "APP_WEBSITE_DISPLAY",
    "AUTHOR",
    "AUTHOR_ALIAS",
    "AUTHOR_NAME",
    "BIO",
    "COMPANY",
    "COMPANY_SUBTITLE",
    "EXPERIENCE_YEARS",
    "HIGHLIGHTS",
    "LOCATION",
    "PROFILE_SOURCE",
    "ROLE",
    "SERVICES",
    "SOCIALS",
    "STATS",
    "TAGLINE",
    "THIRD_PARTY_CREDITS",
    "TOOLS",
    "WHATSAPP_DISPLAY",
    "WHATSAPP_URL",
]
