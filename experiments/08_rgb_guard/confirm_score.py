"""Import the original scorer first to disambiguate the legacy 02/evaluate.py module."""
import score08,report_tables
from second_pass import MORE,setup
from extension_score import run
if __name__=='__main__':
    setup()
    assert '07_reconstruction' in score08.ref.__code__.co_filename
    score08.measure('confirmation',MORE)
    report_tables.build('confirmation')
    run('confirmation')
