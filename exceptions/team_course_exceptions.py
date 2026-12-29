from discord.app_commands import AppCommandError


class BaseTeamCourseError(AppCommandError):
    """Base exception for team course related errors."""


class TeamCourseError(BaseTeamCourseError):
    """Generic team course error."""

    details: str = "An error occurred"
    message: str = "發生錯誤。"
    user_error: bool = True

    def __init__(
        self,
        *,
        user_error: bool | None = None,
        details: str | None = None,
        message: str | None = None,
    ):
        payload = {
            "user_error": user_error if user_error is not None else self.user_error,
            "details": details or self.details,
            "message": message or self.message,
        }
        super().__init__(payload)


class TokenFetchException(TeamCourseError):
    details = "Failed to fetch member token from web"
    message = "無法從網頁服務取得提案連結，請稍後再試。"
