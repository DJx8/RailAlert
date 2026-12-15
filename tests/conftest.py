"""Test configuration for pytest."""
import pytest
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

@pytest.fixture
def sample_html():
    """Sample announcement HTML for testing."""
    return """
    <div class="org_main_bx orgh">
        <h4>Special trains between SMVT Bengaluru and Kollam</h4>
        <p>Train No. 20657/20658 Mangaluru Central - Kollam Special will run via SMVT Bengaluru.</p>
        <p>Dates: 27.12.2026, 28.12.2026</p>
    </div>
    """