from flask import Blueprint, request

from api.response import success_response
from routes_budget_workspace import body
import budget_annual_service as annual

annual_bp = Blueprint('budget_annual', __name__)


@annual_bp.get('/', strict_slashes=False)
def list_annual():
    year = request.args.get('year', type=int)
    return success_response(annual.workspace(year))


@annual_bp.post('/', strict_slashes=False)
def create_annual():
    return success_response(annual.save(body()), status=201)


@annual_bp.put('/<int:expense_id>')
def update_annual(expense_id):
    return success_response(annual.save(body(), expense_id))


@annual_bp.post('/<int:expense_id>/pay')
def pay_annual(expense_id):
    return success_response(annual.pay(expense_id, body()), status=201)


@annual_bp.post('/<int:expense_id>/unpay')
def unpay_annual(expense_id):
    return success_response(annual.unpay(expense_id, body()))


@annual_bp.delete('/<int:expense_id>')
def remove_annual(expense_id):
    return success_response(annual.remove(expense_id, {'version': request.args.get('version', type=int)}))
