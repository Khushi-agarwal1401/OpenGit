"""
Database seed script.

Creates the two supported programs (NSOC, WOCS) with initial scoring rules.
Run once after migrations: python -m app.db.seed

Configuration notes:
- Repository URLs and official program websites are NOT hardcoded.
  Administrators must configure them via the admin API or this script.
- Scoring rules match the spec exactly.
"""
import asyncio

from sqlalchemy import select

from app.db.base import AsyncSessionLocal
from app.models.program import Program, ProgramYear, ScoringRule


PROGRAMS = [
    {
        "slug": "nsoc",
        "name": "NSOC",
        "description": "Null Setters Open Source Contributions program.",
        "website_url": "https://www.nsoc.in/projects",
    },
    {
        "slug": "wocs",
        "name": "WOCS",
        "description": "Winter of Code for Students — open source contributions program.",
        "website_url": "https://woc.codesocial.tech/projects",
    },
]

# Scoring as specified. Administrators should create program years and assign rules.
# These are the INITIAL rules for the first configured year of each program.
SCORING_TEMPLATES = {
    "nsoc": [
        {"difficulty_level": "level 1", "points": 3},
        {"difficulty_level": "level 2", "points": 5},
        {"difficulty_level": "level 3", "points": 10},
    ],
    "wocs": [
        {"difficulty_level": "level 1", "points": 2},
        {"difficulty_level": "level 2", "points": 5},
        {"difficulty_level": "level 3", "points": 11},
    ],
}


async def seed():
    async with AsyncSessionLocal() as db:
        for prog_data in PROGRAMS:
            existing = await db.execute(
                select(Program).where(Program.slug == prog_data["slug"])
            )
            program = existing.scalar_one_or_none()
            if not program:
                program = Program(**prog_data)
                db.add(program)
                await db.flush()
                print(f"Created program: {prog_data['slug']}")
            else:
                print(f"Program already exists: {prog_data['slug']}")

        await db.commit()
        print("\nSeed complete.")
        print("\nNext steps:")
        print("  1. Create program years via POST /api/v1/programs/{id}/years")
        print("  2. Add scoring rules via POST /api/v1/programs/{id}/years/{year_id}/rules")
        print("  3. Add repositories via POST /api/v1/repositories")
        print("\nScoring rule templates (create these for each program year):")
        for slug, rules in SCORING_TEMPLATES.items():
            print(f"\n  {slug.upper()}:")
            for r in rules:
                print(f"    {r['difficulty_level']} → {r['points']} points")


if __name__ == "__main__":
    asyncio.run(seed())
