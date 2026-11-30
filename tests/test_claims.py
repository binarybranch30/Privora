import pytest

from privora.claims import claims_digest, extract_claims, summarize


def value(text, dimension):
    found = [claim for claim in extract_claims(text) if claim.dimension == dimension]
    if not found:
        return None
    if any(claim.status == "AMBIGUOUS" for claim in found) and not any(claim.status == "RESOLVED" for claim in found):
        return "AMBIGUOUS"
    return summarize(found)[dimension].value


TRAINING = [
    ("Customer content is processed solely to provide the service and is never used to train models.", "PROHIBITED"),
    ("Customer-submitted documents are not used for AI model training.", "PROHIBITED"),
    ("We do not and will not use your content to train our models.", "PROHIBITED"),
    ("Your files are never used to develop or improve our AI models.", "PROHIBITED"),
    ("We don't train on your data.", "PROHIBITED"),
    ("We may use submitted content, including documents, to train and improve our machine-learning models.", "PERMITTED"),
    ("Customer-submitted documents are used for AI model training.", "PERMITTED"),
    ("We use the content you upload to improve our AI models.", "PERMITTED"),
    ("Inputs and outputs may be used to train and fine-tune foundation models.", "PERMITTED"),
    ("Customer-submitted documents may be used to improve our AI models unless an applicable opt-out is enabled.", "OPT_OUT"),
    ("We may use your content to train our models, but you can opt out at any time in settings.", "OPT_OUT"),
    ("By default, conversations are used to improve our models.", "OPT_OUT"),
    ("We only use your content to train models if you explicitly opt in.", "OPT_IN"),
    ("Your data will be used for model training only with your prior written consent.", "OPT_IN"),
    ("We use machine learning to detect spam in your inbox.", None),
]

RETENTION = [
    ("We retain customer content for 30 days and then delete it.", "30"),
    ("Uploaded documents are deleted within 7 days of processing.", "7"),
    ("We keep your files for up to ninety days.", "90"),
    ("Content is stored for 12 months for audit purposes.", "360"),
    ("We retain your data for one year.", "365"),
    ("Content is deleted after twenty-one (21) days.", "21"),
    ("We keep uploaded files for forty-five days.", "45"),
    ("Submitted documents are retained for 365 days.", "365"),
    ("We retain your content for as long as necessary to provide the service.", "INDEFINITE"),
    ("Customer content may be stored indefinitely.", "INDEFINITE"),
    ("We do not retain your documents after processing.", "0"),
    ("Files are deleted immediately after processing.", "0"),
    ("We store data for as long as needed, and no longer than 90 days.", "90"),
    ("We retain some information for a period of time.", "AMBIGUOUS"),
    ("You can delete your account from the settings page at any time.", None),
]

SHARING = [
    ("We do not share customer content with third parties.", "NONE"),
    ("We never disclose your documents to any third party.", "NONE"),
    ("We share data only with service providers who process it on our behalf.", "SERVICE_PROVIDERS_ONLY"),
    ("We share content with third-party service providers that help us operate the service.", "SERVICE_PROVIDERS_ONLY"),
    ("We do not share your content with third parties except subprocessors listed in Annex B.", "SERVICE_PROVIDERS_ONLY"),
    ("We may share event data with selected partners.", "PARTNERS"),
    ("We may disclose customer content to our affiliates and advertising partners.", "PARTNERS"),
    ("We may share your information with third parties for their own marketing purposes.", "PARTNERS"),
    ("We may sell aggregated customer data to data brokers.", "SALE"),
    ("We do not sell your personal information.", None),
]

HUMAN = [
    ("No human reviews your content.", "NONE"),
    ("Our employees do not access or read your documents.", "NONE"),
    ("Humans do not review your content except to investigate abuse or comply with law.", "ABUSE_ONLY"),
    ("Authorized personnel may access content only to investigate abuse or at your request.", "ABUSE_ONLY"),
    ("Human reviewers may read submitted content to improve the quality of our service.", "PERMITTED"),
    ("Our team may review and label your documents to evaluate model quality.", "PERMITTED"),
    ("Contractors may view customer data.", "PERMITTED"),
]


# Sentences taken from real published provider terms, each with the reading a careful human gives it.
REAL_TERMS = [
    ("OpenAI will not use Customer Content to develop or improve the Services, unless Customer explicitly agrees to such use.", "training", "OPT_IN"),
    ("We do not train our models on your data by default", "training", "OPT_IN"),
    ("Customer Data, Prompts, and Completions are NOT used to improve Microsoft or third-party products or services without your explicit permission or instruction.", "training", "OPT_IN"),
    ("We will not build generative AI models using customer content without consent.", "training", "OPT_IN"),
    ("Texts are never stored or used for model training without your consent", "training", "OPT_IN"),
    ("Perplexity shall not use (or authorize third parties to use) Customer Content to train, retrain, fine-tune or otherwise improve any generative artificial intelligence models.", "training", "PROHIBITED"),
    ("These LLM providers will not store customer inputs and outputs or use this data to train their services.", "training", "PROHIBITED"),
    ("When enabled, we will not train on your data.", "training", "AMBIGUOUS"),
    ("When “Content Training” is toggled on within Customer’s administrative user settings, Figma may use Customer Content to maintain, improve, and enhance Figma’s products and services by training machine learning and artificial intelligence algorithms and models.", "training", "AMBIGUOUS"),
    ("Google won't use your data to train or fine-tune any AI/ML models without your prior\npermission or instruction.", "training", "OPT_IN"),
    # Not claims about the provider training on customer content.
    ("Customer will not, and will not permit End Users to: (a) use Output to develop models that compete with OpenAI.", "training", None),
    ("Does Atlassian send customer data to any LLM platform to train its services?", "training", None),
    ("You can provide your own training data consisting of prompt-completion pairs for the purposes of fine-tuning a model .", "training", None),
    ("To achieve zero data retention for Google trained models, customers must take additional specific actions within each of these areas:", "training", None),
    ("Perplexity may use Usage Data for any lawful purpose (e.g., to assess the relative popularity of the Services' features or to improve categorization algorithms) without remuneration to Customer.", "training", None),
    ("Note: For information about how we collect and use training information to develop our models that power the Service, please see our Privacy Overview.", "training", None),
    ("4 September 2024 Added information about data processing for new features including fine-tuning of models with your data.", "training", None),
    # Retention.
    ("If this Agreement terminates: (a) the rights granted by OpenAI to Customer will cease immediately; and (b) OpenAI will delete all Customer Content from its systems within thirty days.", "retention", None),
    ("In those cases, response data will be stored for at least 30 days.", "retention", "AMBIGUOUS"),
    ("Customer prompts, file inputs, and model responses aren't stored in the 30-day abuse-monitoring logs.", "retention", None),
    ("Free, Plus, and Business : AI provider retains your data for 30 days or fewer, then deletes it.", "retention", "30"),
    ("After 30 days, deleted content is unrecoverable and moves into permanent deletion.", "retention", "30"),
    ("The period for which Personal Data will be retained and the criteria used to determine that period is as follows:", "retention", None),
    # Sharing.
    ("A sub-processor is a third party engaged by Atlassian who has or may have access to Customer Personal Data for the purpose of helping us provide our products and services to you.", "sharing", "SERVICE_PROVIDERS_ONLY"),
    ("By default, when using Rovo, data is transferred outside of the current site to third party LLM providers (e.g., OpenAI) in order to generate a response.", "sharing", "SERVICE_PROVIDERS_ONLY"),
    ("We may disclose personal data to government authorities or other third parties if we believe doing so is necessary to comply with applicable laws.", "sharing", None),
    ("Categories of data subjects whose Personal Data is Processed: individuals whose Personal Data is provided to Atlassian by or at the direction of Customer, including from Third-Party Products.", "sharing", None),
    # Human access: access controls are not people reading content.
    ("Human reviewers assessing potential abuse can access prompts and completions data only when that data has already been flagged by the abuse monitoring system.", "human_review", "ABUSE_ONLY"),
    ("Vercel personnel are authorized to access Customer Data based on their job function, role and responsibilities.", "human_review", None),
    ("Linear conducts background checks on all new employees and requires all employees to sign a non-disclosure agreement before gaining access to Linear information.", "human_review", None),
    ("Information security policies and standards are reviewed and approved by management at least annually and are made available to all employees.", "human_review", None),
    ("Customer is responsible for evaluating Output for accuracy and suitability for Customer's use case, including by employing human review of Output.", "human_review", None),
]


@pytest.mark.parametrize(("text", "dimension", "expected"), REAL_TERMS)
def test_real_published_terms(text, dimension, expected):
    assert value(text, dimension) == expected


@pytest.mark.parametrize(("text", "expected"), TRAINING)
def test_training(text, expected):
    assert value(text, "training") == expected


@pytest.mark.parametrize(("text", "expected"), RETENTION)
def test_retention(text, expected):
    assert value(text, "retention") == expected


@pytest.mark.parametrize(("text", "expected"), SHARING)
def test_sharing(text, expected):
    assert value(text, "sharing") == expected


@pytest.mark.parametrize(("text", "expected"), HUMAN)
def test_human_review(text, expected):
    assert value(text, "human_review") == expected


def test_negation_is_scoped_to_its_clause():
    text = "We do not sell your data; however, we use your content to train our models."
    assert value(text, "training") == "PERMITTED"


def test_definitions_and_pointers_make_no_claim():
    text = ('"Customer Claim" means a claim alleging that use of the Services (which includes data the provider has used to train a model) infringes rights.\n'
            "Please see our AI Policy for how our models are trained on public data.\n"
            "Learn more about how you can manage content training here.\n"
            "The provider may not train models on Customer Content from the Services.")
    assert value(text, "training") == "PROHIBITED"


def test_headings_make_no_claim():
    assert extract_claims("Human review\nAI training\n4.2 Use of customer content") == []


def test_worst_case_wins_and_quote_is_exact():
    text = ("We never use your files to train our models.\n"
            "We may use aggregated conversations to improve our AI models.")
    state = summarize(extract_claims(text))["training"]
    assert state.value == "PERMITTED"
    assert state.quotes == ("We may use aggregated conversations to improve our AI models.",)
    for claim in extract_claims(text):
        assert claim.quote in text


def test_digest_tracks_meaning_not_wording():
    first = "We never use customer content to train models. We retain content for 30 days."
    reworded = "Customer content is not used for model training. Content is kept for 30 days and then deleted."
    changed = "We may use customer content to train models. We retain content for 30 days."
    assert claims_digest(summarize(extract_claims(first))) == claims_digest(summarize(extract_claims(reworded)))
    assert claims_digest(summarize(extract_claims(first))) != claims_digest(summarize(extract_claims(changed)))


def test_missing_dimensions_are_reported():
    states = summarize(extract_claims("We retain content for 30 days."))
    assert states["retention"].status == "RESOLVED"
    assert {states[name].status for name in ("training", "sharing", "human_review")} == {"MISSING"}
