from pydantic import BaseModel, Field


class LoginBody(BaseModel):
    username: str
    password: str


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class SchoolChallengeBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)


class SchoolLoginBody(LoginBody):
    challenge_id: str = Field(min_length=1, max_length=100)
    captcha: str = Field(default='', max_length=40)
    reauth_code: str = Field(default='', max_length=40)


class SchoolReauthCodeBody(SchoolChallengeBody):
    challenge_id: str = Field(min_length=1, max_length=100)
