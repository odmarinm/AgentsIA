"""Steps for the error-handling scenarios of features/user/known_issues.feature."""
from behave import given, when

from src.builders.user_builder import UserBuilder, unique_username
from src.interactors.user_interactor import UserInteractor


@given("a username that does not exist")
def step_username_that_does_not_exist(context):
    # Random username on every run: it has never been created on the shared server.
    context.payload = UserBuilder().with_id().with_username(unique_username("ghost")).build()


@when("I update the user that does not exist")
def step_update_missing_user(context):
    context.response = UserInteractor().update_user(context.payload["username"], context.payload)


@when("I delete the user that does not exist")
def step_delete_missing_user(context):
    context.response = UserInteractor().delete_user(context.payload["username"])
