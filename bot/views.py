import uuid as _uuid
import logging
from django.shortcuts import render, get_object_or_404, redirect
from django.db import DatabaseError, transaction
from django.db.models import Sum, Count, Q, Subquery, OuterRef, Exists, F
from django.db.models.functions import TruncHour, TruncDay, TruncMonth
from django.core.paginator import Paginator
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponseForbidden
from django.utils import timezone
from django.conf import settings
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlencode
import json as _json
from .models import (
    User, BlockedUser, Profile, Transfer, VipUser, Para, Chat, Giveaway,
    Game, GamePlayer, GamePhase, GroupBalance, BlockGroups, AdminLoginToken,
    ChatRoleOrder, GroupMoreSet,
    DarkCoinWallet, BitcoinRate, DarkCoinTransaction,
    DiamondPriceSetting,
)
from .diamond_prices import (
    PRICE_DEFINITIONS,
    ensure_default_prices,
    group_price_definitions,
    parse_price_updates,
)

logger = logging.getLogger(__name__)

# ── Rol tizimlari ──────────────────────────────────────────────────────────────
# Kalit = botdagi RoleNames qiymati (bazada shu holda saqlanadi)
class RoleNames:
    DON = "🤵🏻 Don"
    MAFIA = "🤵🏼 Mafia"
    KOMISSAR = "🕵🏼 Komissar katani"
    DOKTOR = "👨🏼‍⚕️️ Doktor"
    SERJANT = "👮🏼 Serjant"
    FUQARO = "👨🏼 Tinch axoli"
    DAYDI = "🧙‍♂️ Daydi"
    KEZUVCHI = "💊 Anistizolog"
    ADVOKAT = "👨🏼‍💼 Advokat"
    SUIDSID = "🤦🏼 Suidsid"
    JANOB = "🎖 Janob"
    ALIKHANOV = "🎅🏻 Alikhanov"
    BORI = "🦎Buqalamun"
    QOTIL = "🔪 Qotil"
    OVCHI = "🥷 Убийца"
    AFSUNGAR = "💣 Afsungar"
    AFERIST = "🤹🏻 Aferist"
    GAZABDOR = "🧌 G'azabkor"
    SEHRGAR = "🧙 Sehrgar"
    JURNALIST = "👩🏼‍💻 Jurnalist"
    KOLDUN = "⚡️ Koldun"
    JOKER = "🤡 Joker"
    MINIOR = "☠️  Minior"
    KIMYOGAR = "👨‍🔬 Kimyogar"
    FITNACHI = "😈 Fitnachi"
    VAMPIR = "🧛🏻 Vampir"

ROLE_TEAMS = {
    'KOMISSAR': 'tinch',
    'SERJANT':  'tinch',
    'KOLDUN':   'tinch',
    'DAYDI':    'tinch',
    'DOKTOR':   'tinch',
    'KEZUVCHI': 'tinch',
    'FUQARO':   'tinch',
    'JANOB':    'tinch',
    'ALIKHANOV': 'tinch',
    'AFSUNGAR': 'tinch',
    'DON':      'mafia',
    'MAFIA':    'mafia',
    'ADVOKAT':  'mafia',
    'OVCHI':    'mafia',
    'JURNALIST':'mafia',
    'FITNACHI': 'yakka',
    'AFERIST':  'yakka',
    'GAZABDOR': 'yakka',
    'JOKER':    'yakka',
    'KIMYOGAR': 'yakka',
    'MINIOR':   'yakka',
    'QOTIL':    'yakka',
    'SUIDSID':  'yakka',
    'VAMPIR':   'yakka',
    'BORI':     'yakka',
    'SEHRGAR':  'yakka',
}

DEFAULT_ROLE_ORDER = [
    'DON',       'KOMISSAR',  'DOKTOR',    'FUQARO',
    'KOLDUN',    'DAYDI',     'MAFIA',     'KEZUVCHI',
    'BORI',      'AFSUNGAR',  'FUQARO',    'SUIDSID',
    'ADVOKAT',   'QOTIL',     'ALIKHANOV', 'JANOB',
    'JURNALIST', 'AFERIST',   'FITNACHI',    'SEHRGAR',
    'AFSUNGAR',  'SERJANT',   'MAFIA',     'GAZABDOR',
    'OVCHI',     'BORI',      'MINIOR',    'KIMYOGAR',
    'AFSUNGAR',  'JOKER',
    'FUQARO',    'BORI',      'AFSUNGAR',  'FUQARO',
    'MAFIA',     'QOTIL',     'FUQARO',    'AFSUNGAR',
    'BORI',      'MAFIA',     'FUQARO',    'AFSUNGAR',
    'FUQARO',    'QOTIL',     'MAFIA',     'FUQARO',
    'BORI',      'AFSUNGAR',  'FUQARO',    'MAFIA',
    'FUQARO',    'QOTIL',     'AFSUNGAR',  'FUQARO',
    'MAFIA',     'BORI',      'FUQARO',    'AFSUNGAR',
    'FUQARO',    'MAFIA',
]
UNIQUE_ORDER_ROLES = {'FITNACHI': 'Fitnachi', 'ALIKHANOV': 'Alikhanov'}
MAX_PLAYER_OPTIONS = (10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60)


def _normalize_role_order(roles):
    """Eski custom prefiksni saqlab, tartibni aniq 60 elementga moslaydi."""
    valid_roles = set(ROLE_TEAMS)
    if not isinstance(roles, list) or any(role not in valid_roles for role in roles):
        return list(DEFAULT_ROLE_ORDER)
    normalized = roles[:60] + DEFAULT_ROLE_ORDER[len(roles):60]
    # Follow the bot's legacy update for the civilian slot at position 15.
    if normalized[14] == 'FUQARO' and 'ALIKHANOV' not in normalized:
        normalized[14] = 'ALIKHANOV'
    elif len(roles) < 15 and 'ALIKHANOV' in roles:
        normalized[14] = 'FUQARO'
    return normalized


def _get_group_max_players(chat_id):
    """Panel GET so'rovida DB ga yozmasdan limitni xavfsiz o'qiydi."""
    try:
        max_players = (
            GroupMoreSet.objects.filter(chat_id=chat_id)
            .values_list('max_players', flat=True)
            .first()
        )
    except DatabaseError:
        logger.exception("GroupMoreSet limitini o'qib bo'lmadi: chat_id=%s", chat_id)
        return 30
    return max_players if max_players in MAX_PLAYER_OPTIONS else 30


def _validate_role_order(roles):
    """Har bir o'yinchilar sonida mafia < tinch bo'lishini tekshiradi."""
    errors = []
    for key, name in UNIQUE_ORDER_ROLES.items():
        if roles.count(key) > 1:
            errors.append(f"{name} bir o'yinda faqat bitta bo'lishi mumkin.")
    for n in range(4, len(roles) + 1):
        sl = roles[:n]
        mafia = sum(1 for r in sl if ROLE_TEAMS.get(r) == 'mafia')
        tinch = sum(1 for r in sl if ROLE_TEAMS.get(r) == 'tinch')
        if mafia >= tinch:
            errors.append(f"{n} kishi: mafia ({mafia}) ≥ tinch ({tinch})")
    return errors


def _stat_period_filter(period):
    now = timezone.now()
    opts = {
        'today': (now.replace(hour=0, minute=0, second=0, microsecond=0), 'Bugun'),
        'week':  (now - timedelta(days=7),   'Shu hafta'),
        'month': (now - timedelta(days=30),  'Shu oy'),
        'year':  (now - timedelta(days=365), 'Shu yil'),
    }
    return opts.get(period, (None, 'Barcha vaqt'))


def _apply_date_filter(qs, date_filter='', date_from='', date_to='', field='created_at'):
    now = timezone.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    date_filter_map = {
        'today':     {f'{field}__gte': today_start},
        'yesterday': {f'{field}__gte': today_start - timedelta(days=1), f'{field}__lt': today_start},
        'week':      {f'{field}__gte': now - timedelta(days=7)},
        'month':     {f'{field}__gte': now - timedelta(days=30)},
        'year':      {f'{field}__gte': now - timedelta(days=365)},
    }
    if date_filter in date_filter_map:
        return qs.filter(**date_filter_map[date_filter])
    if date_from:
        qs = qs.filter(**{f'{field}__date__gte': date_from})
    if date_to:
        qs = qs.filter(**{f'{field}__date__lte': date_to})
    return qs


def _chart_bucket_key(dt, trunc_type):
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.utc)
    if trunc_type == 'hour':
        return dt.strftime('%Y-%m-%d %H')
    if trunc_type == 'day':
        return dt.strftime('%Y-%m-%d')
    return dt.strftime('%Y-%m')


def _build_chart_buckets(period, now=None):
    now = now or timezone.now()
    cfg = {
        '12h':   (now - timedelta(hours=12), TruncHour,  'hour',  '%H:00', timedelta(hours=1)),
        '24h':   (now - timedelta(hours=24), TruncHour,  'hour',  '%H:00', timedelta(hours=1)),
        'today': (now.replace(hour=0, minute=0, second=0, microsecond=0), TruncHour, 'hour', '%H:00', timedelta(hours=1)),
        'week':  (now - timedelta(days=7),   TruncDay,   'day',   '%d.%m', timedelta(days=1)),
        'month': (now - timedelta(days=30),  TruncDay,   'day',   '%d.%m', timedelta(days=1)),
        'year':  (now - timedelta(days=365), TruncMonth, 'month', '%m.%Y', None),
    }
    start, trunc_fn, trunc_type, fmt, delta = cfg.get(period, cfg['12h'])

    buckets = []
    if trunc_type == 'month':
        cur = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        while cur <= now:
            buckets.append(cur)
            cur = cur.replace(year=cur.year + (1 if cur.month == 12 else 0),
                              month=cur.month % 12 + 1)
    elif trunc_type == 'hour':
        cur = start.replace(minute=0, second=0, microsecond=0)
        while cur <= now:
            buckets.append(cur)
            cur += delta
    else:
        cur = start.replace(hour=0, minute=0, second=0, microsecond=0)
        while cur <= now:
            buckets.append(cur)
            cur += delta

    return start, trunc_fn, trunc_type, fmt, buckets


def _chart_series(qs, field, start, trunc_fn, trunc_type, buckets, fmt):
    counts = {}
    for row in (
        qs.filter(**{f'{field}__gte': start})
        .annotate(bucket=trunc_fn(field))
        .values('bucket')
        .annotate(count=Count('id'))
        .order_by('bucket')
    ):
        counts[_chart_bucket_key(row['bucket'], trunc_type)] = row['count']

    return {
        'labels': [b.strftime(fmt) for b in buckets],
        'values': [counts.get(_chart_bucket_key(b, trunc_type), 0) for b in buckets],
    }


@login_required
def dashboard(request):
    sp = request.GET.get('sp', '')
    start_dt, period_label = _stat_period_filter(sp)

    def gte(qs, field='created_at'):
        return qs.filter(**{f'{field}__gte': start_dt}) if start_dt else qs

    total_users = User.objects.filter(profile__isnull=False).count()
    total_vip = VipUser.objects.count()
    total_chats = Chat.objects.count()
    active_games_count = Game.objects.filter(is_active=True).count()

    period_games = gte(Game.objects.all()).count()
    period_players = gte(GamePlayer.objects.all(), 'joined_at').count()
    period_new_chats = gte(Chat.objects.all()).count()
    transfers_qs = gte(Transfer.objects.all())
    period_transfers = transfers_qs.count()
    dollar_total = transfers_qs.filter(type='dollar').aggregate(s=Sum('amount'))['s'] or 0
    diamond_total = transfers_qs.filter(type='diamond').aggregate(s=Sum('amount'))['s'] or 0

    top_players = Profile.objects.select_related('user').order_by('-wins')[:10]
    richest = Profile.objects.select_related('user').order_by('-dollar')[:10]
    recent_transfers = Transfer.objects.select_related('from_user', 'to_user').order_by('-created_at')[:10]
    recent_active = (
        Game.objects.filter(is_active=True)
        .select_related('chat')
        .annotate(
            total_pl=Count('players', distinct=True),
            alive_pl=Count('players', filter=Q(players__is_alive=True), distinct=True),
        )
        .order_by('-created_at')[:6]
    )

    return render(request, 'bot/dashboard.html', {
        'total_users': total_users,
        'total_vip': total_vip,
        'total_chats': total_chats,
        'active_games_count': active_games_count,
        'period_games': period_games,
        'period_players': period_players,
        'period_transfers': period_transfers,
        'period_new_chats': period_new_chats,
        'dollar_total': dollar_total,
        'diamond_total': diamond_total,
        'top_players': top_players,
        'richest': richest,
        'recent_transfers': recent_transfers,
        'recent_active': recent_active,
        'sp': sp,
        'period_label': period_label,
    })


@login_required
def dashboard_chart_data(request):
    period = request.GET.get('period', '12h')
    start, trunc_fn, trunc_type, fmt, buckets = _build_chart_buckets(period)
    games = _chart_series(Game.objects, 'created_at', start, trunc_fn, trunc_type, buckets, fmt)
    players = _chart_series(GamePlayer.objects, 'joined_at', start, trunc_fn, trunc_type, buckets, fmt)
    return JsonResponse({
        'labels': games['labels'],
        'games': games['values'],
        'players': players['values'],
    })


@login_required
def diamond_price_settings(request):
    try:
        ensure_default_prices(DiamondPriceSetting)
        amounts = dict(DiamondPriceSetting.objects.values_list('key', 'amount'))
    except DatabaseError:
        logger.exception("Olmos narxlari jadvalini o'qib bo'lmadi")
        return render(request, 'bot/diamond_price_settings.html', {
            'categories': [],
            'storage_error': True,
        }, status=503)

    errors = {}
    if request.method == 'POST':
        values, errors = parse_price_updates(request.POST)
        amounts.update(values)
        if not errors:
            try:
                now = timezone.now()
                with transaction.atomic():
                    rows = list(DiamondPriceSetting.objects.filter(
                        key__in=[item['key'] for item in PRICE_DEFINITIONS]
                    ))
                    for row in rows:
                        row.amount = values[row.key]
                        row.updated_at = now
                    DiamondPriceSetting.objects.bulk_update(rows, ['amount', 'updated_at'])
            except DatabaseError:
                logger.exception("Olmos narxlarini saqlab bo'lmadi")
                messages.error(request, "Narxlarni saqlashda baza xatosi yuz berdi.")
            else:
                messages.success(request, "Narxlar saqlandi. Bot yangi qiymatlarni darhol ishlatadi.")
                return redirect('diamond_price_settings')
        else:
            messages.error(request, "Xato qiymatlarni to'g'rilab qayta saqlang.")

    return render(request, 'bot/diamond_price_settings.html', {
        'categories': group_price_definitions(amounts, errors),
        'storage_error': False,
    }, status=400 if errors else 200)


@login_required
def active_games(request):
    query = request.GET.get('q', '')
    phase_filter = request.GET.get('phase', '')
    sort = request.GET.get('sort', '-date')

    sort_map = {
        'date': 'created_at', '-date': '-created_at',
        'players': 'total_players', '-players': '-total_players',
        'alive': 'alive_players', '-alive': '-alive_players',
    }
    games = (
        Game.objects.filter(is_active=True)
        .select_related('chat', 'creator')
        .annotate(
            total_players=Count('players', distinct=True),
            alive_players=Count('players', filter=Q(players__is_alive=True), distinct=True),
        )
    )
    if query:
        games = games.filter(
            Q(chat__title__icontains=query) | Q(chat__chat_id__icontains=query)
        )
    if phase_filter:
        games = games.filter(phase=phase_filter)
    games = games.order_by(sort_map.get(sort, '-created_at'))

    qs = urlencode({k: v for k, v in request.GET.items()})
    return render(request, 'bot/active_games.html', {
        'games': games,
        'query': query,
        'phase_filter': phase_filter,
        'sort': sort,
        'qs': qs,
    })


@login_required
def game_detail(request, pk):
    game = get_object_or_404(
        Game.objects.select_related('chat', 'creator').annotate(
            total_players=Count('players', distinct=True),
            alive_players=Count('players', filter=Q(players__is_alive=True), distinct=True),
        ),
        pk=pk,
    )
    players = GamePlayer.objects.filter(game=game).select_related('user').order_by('id')
    phases = GamePhase.objects.filter(game=game).order_by('number')
    return render(request, 'bot/game_detail.html', {
        'game': game, 'players': players, 'phases': phases,
    })


@login_required
def users_list(request):
    query = request.GET.get('q', '')
    sort = request.GET.get('sort', '-id')

    sort_map = {
        'name': 'full_name', '-name': '-full_name',
        'dollar': 'profile__dollar', '-dollar': '-profile__dollar',
        'diamond': 'profile__diamond', '-diamond': '-profile__diamond',
        'wins': 'profile__wins', '-wins': '-profile__wins',
        'games': 'profile__games_count', '-games': '-profile__games_count',
        'id': 'id', '-id': '-id',
    }
    users = User.objects.filter(profile__isnull=False).prefetch_related('profile').order_by(sort_map.get(sort, '-id'))

    if query:
        users = users.filter(
            Q(full_name__icontains=query) | Q(mention__icontains=query) | Q(user_id__icontains=query)
        )

    paginator = Paginator(users, 50)
    users = paginator.get_page(request.GET.get('page'))
    return render(request, 'bot/users.html', {'users': users, 'query': query, 'sort': sort})


@login_required
def user_detail(request, user_id):
    user = get_object_or_404(User, id=user_id)
    profile = Profile.objects.filter(user=user).first()
    is_vip = VipUser.objects.filter(user=user).exists()
    is_blocked = BlockedUser.objects.filter(user=user).exists()
    transfers_sent = Transfer.objects.filter(from_user=user).order_by('-created_at')[:20]
    transfers_received = Transfer.objects.filter(to_user=user).order_by('-created_at')[:20]
    pairs = Para.objects.filter(Q(user1=user) | Q(user2=user)).select_related('user1', 'user2')[:10]

    return render(request, 'bot/user_detail.html', {
        'user': user, 'profile': profile,
        'is_vip': is_vip, 'is_blocked': is_blocked,
        'transfers_sent': transfers_sent, 'transfers_received': transfers_received,
        'pairs': pairs,
    })


@login_required
def transfers_list(request):
    type_filter = request.GET.get('type', '')
    query = request.GET.get('q', '')
    sort = request.GET.get('sort', '-date')
    date_filter = request.GET.get('date_filter', '')

    sort_map = {
        'amount': 'amount', '-amount': '-amount',
        'date': 'created_at', '-date': '-created_at',
    }
    transfers = Transfer.objects.select_related('from_user', 'to_user').order_by(
        sort_map.get(sort, '-created_at')
    )
    if type_filter:
        transfers = transfers.filter(type=type_filter)
    if query:
        transfers = transfers.filter(
            Q(from_user__full_name__icontains=query) | Q(from_user__mention__icontains=query) |
            Q(to_user__full_name__icontains=query) | Q(to_user__mention__icontains=query) |
            Q(from_user__user_id__icontains=query) | Q(to_user__user_id__icontains=query)
        )
    transfers = _apply_date_filter(transfers, date_filter)

    qs = urlencode({k: v for k, v in request.GET.items() if k != 'page'})
    paginator = Paginator(transfers, 50)
    transfers = paginator.get_page(request.GET.get('page'))
    return render(request, 'bot/transfers.html', {
        'transfers': transfers,
        'type_filter': type_filter,
        'query': query,
        'sort': sort,
        'date_filter': date_filter,
        'qs': qs,
    })


@login_required
def darkcoin_dashboard(request):
    query = request.GET.get('q', '').strip()
    action_filter = request.GET.get('action', '')
    date_filter = request.GET.get('date_filter', '')

    transactions = DarkCoinTransaction.objects.select_related(
        'wallet__profile__user', 'counterparty_wallet__profile__user'
    ).order_by('-created_at')
    if action_filter in {'buy', 'sell', 'transfer'}:
        transactions = transactions.filter(transaction_type=action_filter)
    if query:
        transactions = transactions.filter(
            Q(wallet__profile__user__full_name__icontains=query) |
            Q(wallet__profile__user__mention__icontains=query) |
            Q(wallet__profile__user__user_id__icontains=query) |
            Q(counterparty_wallet__profile__user__full_name__icontains=query) |
            Q(counterparty_wallet__profile__user__mention__icontains=query) |
            Q(counterparty_wallet__profile__user__user_id__icontains=query) |
            Q(note__icontains=query)
        )
    transactions = _apply_date_filter(transactions, date_filter)

    wallets = DarkCoinWallet.objects.select_related('profile__user')
    totals = wallets.aggregate(total=Sum('balance'))
    buy_stats = DarkCoinTransaction.objects.filter(transaction_type='buy').aggregate(
        coin=Sum('coin_amount'), diamonds=Sum('diamond_amount')
    )
    sell_stats = DarkCoinTransaction.objects.filter(transaction_type='sell').aggregate(
        coin=Sum('coin_amount'), diamonds=Sum('diamond_amount')
    )
    transfer_stats = DarkCoinTransaction.objects.filter(transaction_type='transfer').aggregate(
        coin=Sum('coin_amount'), count=Count('id')
    )
    current_rate = BitcoinRate.objects.order_by('-fetched_at').first()
    baseline_rate = BitcoinRate.objects.filter(is_baseline=True).order_by('fetched_at').first()
    market_change = None
    current_diamond_price = None
    current_uzs_price = None
    if current_rate and baseline_rate and baseline_rate.btc_usd:
        multiplier = current_rate.btc_usd / baseline_rate.btc_usd
        market_change = (multiplier - Decimal('1')) * Decimal('100')
        current_diamond_price = max(
            1,
            int((multiplier * Decimal('40')).to_integral_value(rounding=ROUND_HALF_UP)),
        )
        current_uzs_price = multiplier * Decimal('45000')

    qs = urlencode({k: v for k, v in request.GET.items() if k != 'page'})
    paginator = Paginator(transactions, 50)
    transaction_page = paginator.get_page(request.GET.get('page'))
    return render(request, 'bot/darkcoin.html', {
        'transactions': transaction_page,
        'wallet_count': wallets.count(),
        'holder_count': wallets.filter(balance__gt=0).count(),
        'total_supply': totals['total'] or 0,
        'buy_coin': buy_stats['coin'] or 0,
        'buy_diamonds': buy_stats['diamonds'] or 0,
        'sell_coin': sell_stats['coin'] or 0,
        'sell_diamonds': sell_stats['diamonds'] or 0,
        'transfer_coin': transfer_stats['coin'] or 0,
        'transfer_count': transfer_stats['count'] or 0,
        'transaction_count': DarkCoinTransaction.objects.count(),
        'current_rate': current_rate,
        'baseline_rate': baseline_rate,
        'market_change': market_change,
        'current_diamond_price': current_diamond_price,
        'current_uzs_price': current_uzs_price,
        'recent_rates': BitcoinRate.objects.order_by('-fetched_at')[:20],
        'top_wallets': wallets.filter(balance__gt=0).order_by('-balance')[:20],
        'query': query,
        'action_filter': action_filter,
        'date_filter': date_filter,
        'qs': qs,
    })


@login_required
def vip_list(request):
    query = request.GET.get('q', '')
    sort = request.GET.get('sort', '-date')

    sort_map = {
        'name': 'user__full_name', '-name': '-user__full_name',
        'date': 'created_at', '-date': '-created_at',
    }
    vips = VipUser.objects.select_related('user').order_by(sort_map.get(sort, '-created_at'))
    if query:
        vips = vips.filter(
            Q(user__full_name__icontains=query) |
            Q(user__mention__icontains=query) |
            Q(user__user_id__icontains=query)
        )

    qs = urlencode({k: v for k, v in request.GET.items() if k != 'page'})
    paginator = Paginator(vips, 50)
    vips = paginator.get_page(request.GET.get('page'))
    return render(request, 'bot/vip.html', {
        'vips': vips,
        'query': query,
        'sort': sort,
        'qs': qs,
    })


@login_required
def top_players(request):
    query = request.GET.get('q', '')
    sort = request.GET.get('sort', '-wins')

    sort_map = {
        'wins': 'wins', '-wins': '-wins',
        'games': 'games_count', '-games': '-games_count',
        'dollar': 'dollar', '-dollar': '-dollar',
        'diamond': 'diamond', '-diamond': '-diamond',
        'name': 'user__full_name', '-name': '-user__full_name',
    }
    profiles = Profile.objects.select_related('user').order_by(sort_map.get(sort, '-wins'))
    if query:
        profiles = profiles.filter(
            Q(user__full_name__icontains=query) |
            Q(user__mention__icontains=query) |
            Q(user__user_id__icontains=query)
        )

    qs = urlencode({k: v for k, v in request.GET.items() if k != 'page'})
    paginator = Paginator(profiles, 50)
    profiles = paginator.get_page(request.GET.get('page'))
    return render(request, 'bot/top.html', {
        'profiles': profiles,
        'query': query,
        'sort': sort,
        'qs': qs,
    })


@login_required
def blocked_list(request):
    query = request.GET.get('q', '')
    sort = request.GET.get('sort', '-date')

    sort_map = {
        'name': 'user__full_name', '-name': '-user__full_name',
        'date': 'created_at', '-date': '-created_at',
    }
    blocked = BlockedUser.objects.select_related('user').order_by(sort_map.get(sort, '-created_at'))
    if query:
        blocked = blocked.filter(
            Q(user__full_name__icontains=query) |
            Q(user__mention__icontains=query) |
            Q(user__user_id__icontains=query)
        )

    qs = urlencode({k: v for k, v in request.GET.items() if k != 'page'})
    paginator = Paginator(blocked, 50)
    blocked = paginator.get_page(request.GET.get('page'))
    return render(request, 'bot/blocked.html', {
        'blocked': blocked,
        'query': query,
        'sort': sort,
        'qs': qs,
    })


@login_required
def block_user(request):
    if request.method == 'POST':
        user_id_input = request.POST.get('user_id', '').strip()
        user = None
        if user_id_input.isdigit():
            user = User.objects.filter(user_id=int(user_id_input)).first()
        if not user:
            user = User.objects.filter(
                Q(full_name__icontains=user_id_input) | Q(mention__icontains=user_id_input)
            ).first()
        if not user:
            messages.error(request, f'Foydalanuvchi topilmadi: {user_id_input}')
        elif BlockedUser.objects.filter(user=user).exists():
            messages.warning(request, f'{user.full_name or user.mention} allaqachon bloklangan.')
        else:
            BlockedUser.objects.create(user=user)
            messages.success(request, f'{user.full_name or user.mention} bloklandi.')
    return redirect('blocked')


@login_required
def unblock_user(request, blocked_id):
    if request.method == 'POST':
        blocked = get_object_or_404(BlockedUser, id=blocked_id)
        name = blocked.user.full_name or blocked.user.mention
        blocked.delete()
        messages.success(request, f'{name} blokdan chiqarildi.')
    return redirect('blocked')


@login_required
def giveaways_list(request):
    query = request.GET.get('q', '')
    sort = request.GET.get('sort', '-date')
    status_filter = request.GET.get('status', 'active')
    date_filter = request.GET.get('date_filter', '')

    sort_map = {
        'total': 'total_amount', '-total': '-total_amount',
        'remaining': 'remaining_amount', '-remaining': '-remaining_amount',
        'distributed': 'distributed', '-distributed': '-distributed',
        'date': 'created_at', '-date': '-created_at',
    }
    chat_title_sq = Chat.objects.filter(chat_id=OuterRef('chat_id')).values('title')[:1]
    giveaways = (
        Giveaway.objects.select_related('creator')
        .annotate(
            chat_title=Subquery(chat_title_sq),
            distributed=F('total_amount') - F('remaining_amount'),
        )
    )
    if status_filter == 'active':
        giveaways = giveaways.filter(remaining_amount__gt=0)
    elif status_filter == 'completed':
        giveaways = giveaways.filter(remaining_amount=0)
    if query:
        chat_ids = Chat.objects.filter(
            Q(title__icontains=query) | Q(chat_id__icontains=query)
        ).values('chat_id')
        giveaways = giveaways.filter(
            Q(creator__full_name__icontains=query) |
            Q(creator__mention__icontains=query) |
            Q(creator__user_id__icontains=query) |
            Q(chat_id__in=Subquery(chat_ids))
        )
    giveaways = _apply_date_filter(giveaways, date_filter)
    giveaways = giveaways.order_by(sort_map.get(sort, '-created_at'))

    qs = urlencode({k: v for k, v in request.GET.items() if k != 'page'})
    paginator = Paginator(giveaways, 50)
    giveaways = paginator.get_page(request.GET.get('page'))
    return render(request, 'bot/giveaways.html', {
        'giveaways': giveaways,
        'query': query,
        'sort': sort,
        'status_filter': status_filter,
        'date_filter': date_filter,
        'qs': qs,
    })


@login_required
def chats_list(request):
    query = request.GET.get('q', '')
    type_filter = request.GET.get('type', '')
    status_filter = request.GET.get('status', '')
    sort = request.GET.get('sort', '-date')
    date_filter = request.GET.get('date_filter', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')

    balance_sq = Subquery(
        GroupBalance.objects.filter(chat_id=OuterRef('chat_id')).values('balance')[:1]
    )
    chats = Chat.objects.annotate(
        games_count=Count('games', distinct=True),
        balance=balance_sq,
        is_blocked=Exists(BlockGroups.objects.filter(chat_id=OuterRef('chat_id'))),
    )

    if query:
        chats = chats.filter(Q(title__icontains=query) | Q(chat_id__icontains=query))
    if type_filter:
        chats = chats.filter(type=type_filter)
    if status_filter == 'blocked':
        chats = chats.filter(is_blocked=True)
    elif status_filter == 'active':
        chats = chats.filter(is_blocked=False)

    chats = _apply_date_filter(chats, date_filter, date_from, date_to)

    sort_map = {
        'games':    '-games_count',
        '-games':   'games_count',
        'balance':  F('balance').desc(nulls_last=True),
        '-balance': F('balance').asc(nulls_last=True),
        'date':     'created_at',
        '-date':    '-created_at',
    }
    chats = chats.order_by(sort_map.get(sort, '-created_at'))

    qs = urlencode({k: v for k, v in request.GET.items() if k != 'page'})
    paginator = Paginator(chats, 50)
    chats = paginator.get_page(request.GET.get('page'))

    return render(request, 'bot/chats.html', {
        'chats': chats,
        'query': query,
        'type_filter': type_filter,
        'status_filter': status_filter,
        'sort': sort,
        'date_filter': date_filter,
        'date_from': date_from,
        'date_to': date_to,
        'qs': qs,
    })


@login_required
def chat_toggle_block(request, pk):
    if request.method == 'POST':
        chat = get_object_or_404(Chat, pk=pk)
        block_obj = BlockGroups.objects.filter(chat_id=chat.chat_id).first()
        if block_obj:
            block_obj.delete()
            messages.success(request, f'"{chat.title}" blokdan chiqarildi.')
        else:
            BlockGroups.objects.create(chat_id=chat.chat_id)
            messages.warning(request, f'"{chat.title}" bloklandi.')
    return redirect(request.POST.get('next', '/chats/'))


@login_required
def chat_clear_balance(request, pk):
    if request.method == 'POST':
        chat = get_object_or_404(Chat, pk=pk)
        GroupBalance.objects.filter(chat_id=chat.chat_id).update(
            balance=0, last_reset_at=timezone.now()
        )
        messages.success(request, f'"{chat.title}" balansi tozalandi.')
    return redirect(request.POST.get('next', '/chats/'))


# ── Magic Link autentifikatsiya ────────────────────────────────────────────────
# Django auth sistemasidan to'liq mustaqil — faqat session ishlatadi.

def magic_login(request):
    """
    Botdan yuborilgan magic-link token orqali foydalanuvchi sessiyasini ochadi.
    Django auth.User bilan hech qanday aloqasi yo'q.
    """
    token_str = request.GET.get('token', '').strip()

    if not token_str:
        return render(request, 'bot/magic_error.html', {'reason': 'no_token'})

    try:
        token_uuid = _uuid.UUID(token_str)
    except ValueError:
        return render(request, 'bot/magic_error.html', {'reason': 'invalid'})

    try:
        auth_token = AdminLoginToken.objects.get(token=token_uuid)
    except AdminLoginToken.DoesNotExist:
        return render(request, 'bot/magic_error.html', {'reason': 'invalid'})

    if not auth_token.is_valid():
        auth_token.delete()
        return render(request, 'bot/magic_error.html', {'reason': 'expired'})

    telegram_user_id = auth_token.user_id
    tg_chat_id = auth_token.chat_id  # delete() dan oldin saqlaymiz
    auth_token.delete()  # Bir martalik — darhol o'chiramiz

    # Faqat session — Django auth bilan aloqa yo'q
    request.session['tg_user_id'] = telegram_user_id
    request.session['tg_chat_id'] = tg_chat_id
    request.session['tg_authenticated'] = True
    request.session.set_expiry(86400)  # 24 soat

    return redirect('group_dashboard')


def magic_login_error(request):
    """Session yo'q yoki muddati o'tgan foydalanuvchilar uchun."""
    return render(request, 'bot/magic_error.html', {'reason': 'session_expired'})


def generate_panel_link(request):
    """
    Bot → Django: magic-link URL yaratib qaytaradi.

    GET /api/generate-link/?chat_id=-1001234567890

    Response: {"url": "https://domain/group/<uuid>/", "expires_at": "2026-..."}
    """
    chat_id_raw = request.GET.get('chat_id', '').strip()
    if not chat_id_raw:
        return JsonResponse({'error': 'chat_id required'}, status=400)
    try:
        chat_id = int(chat_id_raw)
    except ValueError:
        return JsonResponse({'error': 'invalid chat_id'}, status=400)

    # Bir vaqtda faqat bitta aktiv token — eskisini o'chiramiz
    AdminLoginToken.objects.filter(chat_id=chat_id).delete()

    expires_at = timezone.now() + timedelta(days=1)
    token_obj = AdminLoginToken.objects.create(
        user_id=0,       # bot generate qilganda user_id shart emas
        chat_id=chat_id,
        expires_at=expires_at,
    )
    url = f"{settings.DASHBOARD_URL}/group/{token_obj.token}/"
    return JsonResponse({'url': url, 'expires_at': expires_at.isoformat()})


# ── Guruh egasi / admin uchun sahifa ──────────────────────────────────────────

def panel_entry(request, token):
    """
    GET /group/<uuid:token>/
    Token orqali sessiya ochadi va guruh paneliga yo'naltiradi.
    """
    try:
        obj = AdminLoginToken.objects.get(token=token)
    except AdminLoginToken.DoesNotExist:
        return render(request, 'bot/magic_error.html', {'reason': 'invalid'})

    if timezone.now() > obj.expires_at:
        obj.delete()
        return render(request, 'bot/magic_error.html', {'reason': 'expired'})

    tg_chat_id = obj.chat_id

    if not tg_chat_id:
        return render(request, 'bot/magic_error.html', {'reason': 'no_chat'})

    request.session['tg_chat_id'] = tg_chat_id
    request.session['tg_authenticated'] = True
    request.session.set_expiry(86400)
    return redirect('group_dashboard')


def _tg_auth_required(request):
    """Session tekshiradi, False bo'lsa error response qaytaradi."""
    return request.session.get('tg_authenticated') and request.session.get('tg_chat_id')


def group_dashboard(request):
    if not _tg_auth_required(request):
        return redirect('magic_login_error')

    tg_chat_id = request.session['tg_chat_id']
    chat = Chat.objects.filter(chat_id=tg_chat_id).first()
    if not chat:
        return render(request, 'bot/magic_error.html', {'reason': 'no_chat'})

    total_games = Game.objects.filter(chat=chat).count()
    active_game = (
        Game.objects.filter(chat=chat, is_active=True)
        .annotate(
            total_pl=Count('players', distinct=True),
            alive_pl=Count('players', filter=Q(players__is_alive=True), distinct=True),
        )
        .order_by('-created_at')
        .first()
    )
    balance_obj = GroupBalance.objects.filter(chat_id=tg_chat_id).first()
    balance = balance_obj.balance if balance_obj else 0
    max_players = _get_group_max_players(tg_chat_id)

    return render(request, 'bot/group_dashboard.html', {
        'chat': chat,
        'total_games': total_games,
        'active_game': active_game,
        'balance': balance,
        'max_players': max_players,
        'max_player_options': MAX_PLAYER_OPTIONS,
    })


def group_max_players(request):
    if not _tg_auth_required(request):
        return HttpResponseForbidden()
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'method_not_allowed'}, status=405)

    try:
        data = _json.loads(request.body)
        max_players = data['max_players']
    except (KeyError, TypeError, ValueError, _json.JSONDecodeError):
        return JsonResponse({'ok': False, 'error': 'bad_request'}, status=400)

    if (
        isinstance(max_players, bool)
        or not isinstance(max_players, int)
        or max_players not in MAX_PLAYER_OPTIONS
    ):
        return JsonResponse({'ok': False, 'error': 'invalid_max_players'}, status=400)

    try:
        GroupMoreSet.objects.update_or_create(
            chat_id=request.session['tg_chat_id'],
            defaults={'max_players': max_players},
        )
    except DatabaseError:
        logger.exception(
            "GroupMoreSet limitini saqlab bo'lmadi: chat_id=%s",
            request.session['tg_chat_id'],
        )
        return JsonResponse(
            {'ok': False, 'error': 'settings_storage_unavailable'},
            status=503,
        )
    return JsonResponse({'ok': True, 'max_players': max_players})


def group_chart_data(request):
    if not _tg_auth_required(request):
        return HttpResponseForbidden()

    tg_chat_id = request.session['tg_chat_id']
    chat = Chat.objects.filter(chat_id=tg_chat_id).first()
    if not chat:
        return JsonResponse({'labels': [], 'games': [], 'players': []})

    period = request.GET.get('period', 'week')
    start, trunc_fn, trunc_type, fmt, buckets = _build_chart_buckets(period)
    games = _chart_series(
        Game.objects.filter(chat=chat), 'created_at', start, trunc_fn, trunc_type, buckets, fmt
    )
    players = _chart_series(
        GamePlayer.objects.filter(game__chat=chat), 'joined_at', start, trunc_fn, trunc_type, buckets, fmt
    )
    return JsonResponse({
        'labels': games['labels'],
        'games': games['values'],
        'players': players['values'],
    })


def group_role_order(request):
    if not _tg_auth_required(request):
        return redirect('magic_login_error')

    tg_chat_id = request.session['tg_chat_id']
    chat = Chat.objects.filter(chat_id=tg_chat_id).first()

    obj = ChatRoleOrder.objects.filter(chat_id=tg_chat_id).first()
    # Opening the editor must never modify a saved order.
    displayed_roles = _normalize_role_order(obj.roles if obj else [])
    valid_roles = set(ROLE_TEAMS)

    if request.method == 'POST':
        try:
            data = _json.loads(request.body)
            roles = data['roles']
        except (KeyError, TypeError, ValueError, _json.JSONDecodeError):
            return JsonResponse({'ok': False, 'error': 'bad_request'}, status=400)

        if not isinstance(roles, list) or len(roles) != 60:
            return JsonResponse({'ok': False, 'error': 'roles_must_contain_60_items'}, status=400)

        bad = [r for r in roles if r not in valid_roles]
        if bad:
            return JsonResponse({'ok': False, 'error': f"Noto'g'ri kalit: {bad[0]}"}, status=400)

        errs = _validate_role_order(roles)
        if errs:
            return JsonResponse({'ok': False, 'errors': errs}, status=422)

        ChatRoleOrder.objects.update_or_create(
            chat_id=tg_chat_id, defaults={'roles': roles},
        )
        return JsonResponse({'ok': True})

    role_names_map = {k: getattr(RoleNames, k) for k in ROLE_TEAMS}
    role_data = [
        {'key': r, 'name': getattr(RoleNames, r, r), 'team': ROLE_TEAMS.get(r, 'unknown')}
        for r in displayed_roles
    ]
    return render(request, 'bot/group_role_order.html', {
        'chat': chat,
        'role_data': role_data,
        'roles_json': _json.dumps(displayed_roles),
        'default_roles_json': _json.dumps(DEFAULT_ROLE_ORDER),
        'role_teams_json': _json.dumps(ROLE_TEAMS),
        'role_names_json': _json.dumps(role_names_map),
        'unique_order_roles_json': _json.dumps(UNIQUE_ORDER_ROLES),
    })
