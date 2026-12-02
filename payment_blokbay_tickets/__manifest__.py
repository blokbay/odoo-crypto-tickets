# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
{
    'name': "Crypto Tickets Split",
    'version': '17.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': "Blokbay crypto ticket sales (USDT, USDC) with automatic revenue split: up to 7 wallets per product or event (organizer, venue, artists), paid at checkout, summary per event. Works with Odoo Events.",
    'description': " ",
    'author': "Blokbay",
    'website': "https://blokbay.com",
    'support': "mail@blokbay.com",
    'depends': ['payment_blokbay', 'sale'],
    'data': [
        'security/ir.model.access.csv',
        'views/views.xml',
    ],
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
