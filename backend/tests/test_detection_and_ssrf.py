import pytest
from app.core.ssrf import UnsafeURLError
from app.services.adapters.registry import get_default_registry
from app.services.platform_detector import detect_platform


def test_1_valid_github_url_detection():
    det = detect_platform("https://github.com/example-dev/")
    assert det.platform == "github"
    assert det.username == "example-dev"
    assert det.supported is True
    assert det.normalized_url == "https://github.com/example-dev"


def test_2_valid_codeforces_url_detection():
    det = detect_platform("https://codeforces.com/profile/tourist")
    assert det.platform == "codeforces"
    assert det.username == "tourist"
    assert det.supported is True


def test_3_valid_leetcode_url_detection():
    det = detect_platform("https://leetcode.com/u/neal_wu/")
    assert det.platform == "leetcode"
    assert det.username == "neal_wu"
    assert det.supported is True


def test_4_unsupported_domain_and_spoof_rejection():
    # Spoofed path containing github.com must NOT match github!
    spoof = detect_platform("https://evil.example.org/github.com/alice")
    assert spoof.platform == "generic"
    assert spoof.supported is False

    # Personal GitHub Pages site routes to generic, not GitHub API profile
    pages = detect_platform("https://alice.github.io/portfolio")
    assert pages.platform == "generic"
    assert pages.supported is False


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "not-a-url",
        "ftp://github.com/alice",
        "http://localhost:8000/admin",
        "http://127.0.0.1/secret",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/internal",
        "https://user:pass@github.com/alice",
        "https://github.com/explore",
    ],
)
def test_5_invalid_and_ssrf_url_rejection(bad_url):
    with pytest.raises(UnsafeURLError):
        detect_platform(bad_url)


def test_9_platform_adapter_selection():
    reg = get_default_registry()
    assert reg.get("github").platform_name == "github"
    assert reg.get("codeforces").platform_name == "codeforces"
    assert reg.get("leetcode").platform_name == "leetcode"
    assert reg.get("kaggle").platform_name == "kaggle"
    assert reg.get("codechef").platform_name == "codechef"
    assert reg.get("hackerrank").platform_name == "hackerrank"
    assert reg.get("linkedin").platform_name == "linkedin"
    assert reg.get("unknown_site").platform_name == "generic"
