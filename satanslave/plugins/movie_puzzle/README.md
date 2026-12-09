# Malayalam Movie Puzzle

A group-based Malayalam cinema title guessing game for SatanSlave.

## Commands

- `/moviegame` — start a puzzle in a Telegram group.
- `/games` — list available games.
- `/gamehelp` — show game rules.

## How to play

1. A hidden Malayalam movie title appears in the group.
2. Players send their guesses as normal group messages.
3. The first correct answer earns points.
4. Use **Hint** to reveal the clue, or **Reveal Letter** to uncover one character. Both reduce the points available for the answer.
5. Use **Next Puzzle**, **Leaderboard**, **Skip**, or **End Game** buttons.

## Persistence and configuration

- Scores and active puzzle state use the existing PostgreSQL `games_sessions` table.
- No additional environment variables, API keys, or database migrations are required.
- The initial movie-title and clue list is bundled in this plugin.

## Notes

Players should enter the movie title in Malayalam. The game ignores spaces and punctuation when checking answers.
