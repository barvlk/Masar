"""Every piece of text the command-line interface shows, in one place.

Keeping them together makes the CLI easy to reword or translate later.
The CLI is in English on purpose: most terminals show Arabic reversed and broken.
(Error messages from auth/ and core/ live next to their rules, in those modules.)
"""

# ---------------- general ----------------
WELCOME = "\n=== Masar: track your days, see your progress ==="
BYE = "Bye! See you tomorrow."
BACK = "Back"
CHOOSE = "Choose a number: "
INVALID_CHOICE = "Please type one of the numbers shown."
YES_NO = " (y/n): "
SAVED = "Saved."
CANCELLED = "Cancelled."

# ---------------- start menu ----------------
START_TITLE = "\n=== Masar ==="
SIGN_UP = "Sign up"
LOG_IN = "Log in"
FORGOT_PASSWORD = "Forgot password"
QUIT = "Quit"

USERNAME = "Username: "
PASSWORD = "Password: "
NEW_PASSWORD = "New password (8-64 characters, a letter and a digit): "
REPEAT_PASSWORD = "Type the password again: "
PASSWORDS_DIFFER = "The two passwords are different. Try again."
CURRENT_PASSWORD = "Current password: "
WELCOME_USER = "Welcome, {name}!"

CODES_TITLE = "\nYour recovery codes:"
CODES_WARNING = (
    "Save these somewhere safe NOW. Each one works once, and you will NOT see them again.\n"
    "If you forget your password, a code is the only way back into your account."
)
CODES_SAVED = "Press Enter once you have saved them... "
FIRST_CATEGORIES = "\nLet's pick your first categories."

RECOVERY_CODE = "Recovery code: "
RECOVERED = "Password changed. You have {left} recovery code(s) left."
FEW_CODES_LEFT = "Running low: make new codes from Account > New recovery codes."

# ---------------- main menu ----------------
MAIN_TITLE = "\n=== Main menu ({name}) ==="
LOG_ENTRY = "Log an entry"
RECENT_ENTRIES = "Recent entries (edit / delete)"
MANAGE_CATEGORIES = "Manage categories"
ACCOUNT = "Account"
LOG_OUT = "Log out"

# ---------------- entries ----------------
NO_CATEGORIES = "You have no categories yet. Add one from Manage categories."
WHICH_CATEGORY = "\nWhich category?"
ENTRY_DATE = "Date (YYYY-MM-DD, Enter = today): "
BAD_DATE = "Use the format YYYY-MM-DD, for example 2026-12-14."
FUTURE_DATE = "That date is in the future."
SKIP_HINT = " [Enter = skip]"
KEEP_HINT = " [Enter = keep {value}]"
NO_ENTRIES = "No entries yet."
RECENT_TITLE = "\nYour latest entries:"
WHAT_TO_DO = "\nWhat do you want to do with it?"
EDIT = "Edit"
DELETE = "Delete"
CONFIRM_DELETE_ENTRY = "Delete this entry for good?"
DELETED = "Deleted."

# ---------------- categories ----------------
CATEGORIES_TITLE = "\n=== Your categories ==="
ACTIVE_LIST = "Active: {names}"
ARCHIVED_LIST = "Archived: {names}"
NONE = "(none)"
ADD_TEMPLATE = "Add a ready-made category"
ADD_CUSTOM = "Create my own category"
ARCHIVE = "Archive a category"
RESTORE = "Restore from archive"
WHICH_TEMPLATE = "\nWhich ready-made category?"
ALL_TEMPLATES_ADDED = "You already have every ready-made category."
ADDED = "Added {name}."
CATEGORY_NAME = "Category name: "
FIELD_NAME = "Field {number} name (Enter = done): "
FIELD_TYPE = "Type of '{name}'?"
FIELD_UNIT = "Unit, e.g. minutes or pages (Enter = none): "
NEED_ONE_FIELD = "Add at least one field."
WHICH_ARCHIVE = "\nWhich category do you want to archive?"
ARCHIVE_NOTE = "It will be hidden, but its old entries stay. You can restore it anytime."
ARCHIVED = "Archived {name}."
NOTHING_ARCHIVED = "Your archive is empty."
WHICH_RESTORE = "\nWhich category do you want to restore?"
RESTORED = "Restored {name}."

# ---------------- account ----------------
ACCOUNT_TITLE = "\n=== Account ==="
CHANGE_PASSWORD = "Change password"
NEW_CODES = "New recovery codes"
EXPORT = "Export my data"
TIME_ZONE = "Time zone"
DELETE_ACCOUNT = "Delete my account"
PASSWORD_CHANGED = "Password changed."
OLD_CODES_STOP = "Your old codes no longer work."
EXPORT_FOLDER = "Folder to save the export in (Enter = {default}): "
EXPORTED = "Exported to: {path}"
CURRENT_TIME_ZONE = "Your time zone is {zone}."
NEW_TIME_ZONE = "New time zone, e.g. Asia/Riyadh (Enter = keep): "
DELETE_WARNING = (
    "\nThis deletes your account and ALL your data, forever. There is no undo.\n"
    "Tip: export your data first if you want a copy."
)
TYPE_USERNAME = "Type your username to confirm: "
ACCOUNT_DELETED = "Your account and all its data were deleted."

# ---------------- field descriptions ----------------
# Shown next to each field so the user knows what to type.
FIELD_HINTS = {
    "number": "number",
    "text": "text",
    "yes/no": "y/n",
    "scale": "1-5",
}
