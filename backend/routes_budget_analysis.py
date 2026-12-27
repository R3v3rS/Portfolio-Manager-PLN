from flask import Blueprint, request

from api.response import success_response
import budget_analysis_service as analysis_service

analysis_bp = Blueprint('budget_analysis', __name__)


@analysis_bp.get('/', strict_slashes=False)
def get_analysis():
    return success_response(analysis_service.analysis(
        period=request.args.get('period', 'month'),
        anchor=request.args.get('anchor') or None))
