@user
@known_issue

Feature: Error handling of the user endpoints (as documented in Swagger)
  As a consumer of the PetStore API
  I want the documented error responses when a user does not exist
  So that my client can handle them

  These scenarios assert the Swagger contract. The team suspects the real API does not
  follow it, so they are excluded from the default run (behave.ini: default_tags).
  Run them with: behave --tags=@known_issue

  Scenario: Updating a user that does not exist returns 404
    Given a username that does not exist
    When I update the user that does not exist
    Then the response status code should be 404

  Scenario: Deleting a user that does not exist returns an ApiResponse error
    Given a username that does not exist
    When I delete the user that does not exist
    Then the response status code should be 404
    And the response body should match the ApiResponse schema
