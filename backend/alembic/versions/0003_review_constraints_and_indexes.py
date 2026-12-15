"""harden review constraints and indexes"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_reviews_quality_score",
        "reviews",
        "quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 100)",
    )
    op.create_check_constraint(
        "ck_review_findings_confidence",
        "review_findings",
        "confidence >= 0 AND confidence <= 100",
    )
    op.create_check_constraint(
        "ck_users_github_id_positive",
        "users",
        "github_id > 0",
    )
    op.create_check_constraint(
        "ck_repositories_github_id_positive",
        "repositories",
        "github_id > 0",
    )
    op.create_check_constraint(
        "ck_pull_requests_github_number_positive",
        "pull_requests",
        "github_number > 0",
    )
    op.create_index("ix_reviews_author_created", "reviews", ["author_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_reviews_author_created", table_name="reviews")
    op.drop_constraint("ck_pull_requests_github_number_positive", "pull_requests", type_="check")
    op.drop_constraint("ck_repositories_github_id_positive", "repositories", type_="check")
    op.drop_constraint("ck_users_github_id_positive", "users", type_="check")
    op.drop_constraint("ck_review_findings_confidence", "review_findings", type_="check")
    op.drop_constraint("ck_reviews_quality_score", "reviews", type_="check")
