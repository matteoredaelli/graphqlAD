# graphqlAD - Read-only GraphQL interface over the msad Active Directory library
# Copyright (C) 2026 - matteo.redaelli@gmail.com
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""GraphQL schema: a single read-only ``Query`` type.

Every field maps to an msad read function. There is intentionally **no
Mutation type**: all msad write operations (add/remove member, change
password, unlock account) are out of scope, so the API is read-only by
construction.

The shared LDAP connection and search base come from the request
:class:`~graphqlad.context.Context`.
"""

from __future__ import annotations

import strawberry
from graphql import GraphQLError
from msad import (
    check_connection,
    disabled_users,
    find_admin_count_accounts,
    find_admin_count_groups,
    find_almost_locked_out,
    find_computers,
    find_computers_by_os,
    find_computers_without_laps,
    find_constrained_delegation,
    find_contacts,
    find_credentials_in_description,
    find_disabled_computers,
    find_distribution_groups,
    find_empty_ous,
    find_expired_accounts,
    find_groups,
    find_inactive_users,
    find_kerberos_preauth_not_required,
    find_managed_service_accounts,
    find_must_change_password,
    find_never_expiring_accounts,
    find_not_delegated,
    find_obsolete_os_computers,
    find_ous,
    find_password_not_required,
    find_rbcd,
    find_recently_created,
    find_recently_modified,
    find_security_groups,
    find_service_accounts,
    find_shadow_credentials,
    find_sid_history,
    find_stale_computers,
    find_unconstrained_delegation,
    find_users,
    find_users_without_email,
    get_computer,
    get_dn,
    get_domain_info,
    get_gpo,
    get_group,
    get_ou,
    get_ou_contents,
    get_password_policy,
    get_password_policy_violations,
    get_privileged_groups,
    get_site,
    get_subnet,
    get_user,
    is_member,
    list_authorized_dhcp_servers,
    list_dfs_namespaces,
    list_dns_records,
    list_dns_zones,
    list_domain_controllers,
    list_empty_groups,
    list_fine_grained_password_policies,
    list_fsmo_roles,
    list_gpos,
    list_replication_conflicts,
    list_replication_connections,
    list_servers,
    list_site_links,
    list_sites,
    list_subnets,
    list_trusts,
    locked_users,
    never_expires_password,
    password_changed_in_days,
    summarize_computer_os,
    user_groups,
    whoami,
)
from msad import (
    decode_entries as _decode_entries,
)
from msad import (
    first_look as _first_look,
)
from msad import (
    get_rootdse_info as _get_rootdse_info,
)
from msad.exceptions import MsadNotFoundError
from msad.group import group_members
from msad.user import (
    has_expired_password,
    has_never_expires_password,
    is_disabled,
    is_locked,
)
from strawberry.types import Info

from .context import Context
from .types import (
    Computer,
    Computers,
    Entries,
    Entry,
    Group,
    Groups,
    Health,
    OsSummary,
    OsSummaryItem,
    Ou,
    Ous,
    User,
    Users,
    UserStatus,
    WhoAmI,
)


def _ctx(info: Info) -> Context:
    return info.context


@strawberry.type
class Query:
    """Read-only queries over Active Directory via msad."""

    # ----- health -------------------------------------------------------
    @strawberry.field(description="Test connectivity/bind without raising.")
    def health(self, info: Info) -> Health:
        ctx = _ctx(info)
        config = ctx.require_config()
        scheme = "ldaps" if config.use_ssl else "ldap"
        target = f"{scheme}://{config.host}:{config.port}"
        auth = "kerberos" if config.uses_kerberos else f"user {config.user!r}"
        try:
            status = check_connection(config)
        except Exception as exc:  # defensive: check_connection should not raise
            return Health(ok=False, target=target, auth=auth, error=str(exc))
        return Health(
            ok=bool(status.get("ok")),
            target=str(status.get("target", target)),
            auth=str(status.get("auth", auth)),
            error=status.get("error"),
        )

    @strawberry.field(
        description='Identity bound as (RFC 4532 "Who Am I?"); works with Kerberos too.'
    )
    def whoami(self, info: Info) -> WhoAmI:
        ctx = _ctx(info)
        return WhoAmI(authzid=whoami(ctx.require_conn()))

    # ----- users --------------------------------------------------------
    @strawberry.field(description="Find users by field (all ANDed; * wildcards ok).")
    def users(
        self,
        info: Info,
        name: str | None = None,
        surname: str | None = None,
        mail: str | None = None,
        sam: str | None = None,
        department: str | None = None,
        city: str | None = None,
        state: str | None = None,
        country: str | None = None,
        limit: int = 0,
    ) -> Users:
        ctx = _ctx(info)
        return Users.of(
            find_users(
                ctx.require_conn(),
                ctx.base,
                name=name,
                surname=surname,
                mail=mail,
                sam=sam,
                department=department,
                city=city,
                state=state,
                country=country,
                limit=limit,
            )
        )

    @strawberry.field(description="Enabled users whose last logon is older than `days`.")
    def inactive_users(
        self, info: Info, days: int = 90, include_never: bool = False, limit: int = 0
    ) -> Users:
        ctx = _ctx(info)
        return Users.of(
            find_inactive_users(
                ctx.require_conn(), ctx.base, days=days, include_never=include_never, limit=limit
            )
        )

    @strawberry.field(description="Get a single user (sAMAccountName/UPN/mail/cn).")
    def user(self, info: Info, identifier: str) -> User | None:
        ctx = _ctx(info)
        return User.from_entry(get_user(ctx.require_conn(), ctx.base, identifier))

    @strawberry.field(description="Groups a user belongs to (nested by default).")
    def user_groups(
        self, info: Info, identifier: str, nested: bool = True, limit: int = 0
    ) -> Groups:
        ctx = _ctx(info)
        return Groups.of(
            user_groups(ctx.require_conn(), ctx.base, limit, identifier, nested=nested)
        )

    @strawberry.field(description="Bundle of boolean status checks for a user.")
    def user_status(self, info: Info, identifier: str) -> UserStatus:
        ctx = _ctx(info)
        conn, base = ctx.require_conn(), ctx.base
        return UserStatus(
            is_disabled=is_disabled(conn, base, identifier),
            is_locked=is_locked(conn, base, identifier),
            has_never_expires_password=has_never_expires_password(conn, base, identifier),
            has_expired_password=has_expired_password(conn, base, identifier),
        )

    @strawberry.field(description="Disabled user accounts (ACCOUNTDISABLE flag).")
    def disabled_users(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(disabled_users(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Locked-out user accounts (lockoutTime >= 1; may include expired lockouts)."
    )
    def locked_users(self, info: Info) -> Users:
        ctx = _ctx(info)
        return Users.of(locked_users(ctx.require_conn(), ctx.base))

    @strawberry.field(description="Users whose password never expires (DONT_EXPIRE_PASSWORD).")
    def never_expires_password(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(never_expires_password(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Is the user's password older than `maxAge` days?")
    def user_password_older_than(
        self, info: Info, identifier: str, max_age: int = 90
    ) -> bool | None:
        ctx = _ctx(info)
        return password_changed_in_days(ctx.require_conn(), ctx.base, identifier, max_age=max_age)

    @strawberry.field(description="Users whose account (not password) never expires.")
    def never_expiring_accounts(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_never_expiring_accounts(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Users whose accountExpires date is in the past.")
    def expired_accounts(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_expired_accounts(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Risk: users with the PASSWD_NOTREQD UAC flag (account may have no password)."
    )
    def password_not_required(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_password_not_required(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Risk: users not requiring Kerberos pre-auth (AS-REP roasting exposure)."
    )
    def kerberos_preauth_not_required(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(
            find_kerberos_preauth_not_required(ctx.require_conn(), ctx.base, limit=limit)
        )

    @strawberry.field(description="Risk: accounts flagged sensitive-and-cannot-be-delegated.")
    def not_delegated(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_not_delegated(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Risk: users with a Service Principal Name set (Kerberoasting exposure)."
    )
    def service_accounts(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_service_accounts(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Users with adminCount=1 (current or stale protected-admin marker)."
    )
    def admin_count_accounts(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_admin_count_accounts(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Enabled users who must change their password at next logon.")
    def must_change_password(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_must_change_password(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Data-quality check: users with no mail attribute set.")
    def users_without_email(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(find_users_without_email(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Enabled users whose badPwdCount is close to the lockout threshold."
    )
    def almost_locked_out(self, info: Info, threshold: int = 4, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(
            find_almost_locked_out(ctx.require_conn(), ctx.base, threshold=threshold, limit=limit)
        )

    @strawberry.field(
        description="Risk: users whose description may contain a plaintext credential."
    )
    def credentials_in_description(
        self, info: Info, keyword: list[str] | None = None, limit: int = 0
    ) -> Users:
        ctx = _ctx(info)
        return Users.of(
            find_credentials_in_description(
                ctx.require_conn(), ctx.base, keywords=keyword, limit=limit
            )
        )

    @strawberry.field(
        description="Risk: users with a msDS-KeyCredentialLink set (Shadow Credentials)."
    )
    def shadow_credentials_users(self, info: Info, limit: int = 0) -> Users:
        ctx = _ctx(info)
        return Users.of(
            find_shadow_credentials(ctx.require_conn(), ctx.base, object_class="user", limit=limit)
        )

    # ----- groups -------------------------------------------------------
    @strawberry.field(description="Search groups by cn/name/sAMAccountName/displayName.")
    def groups(self, info: Info, q: str = "*", limit: int = 0) -> Groups:
        ctx = _ctx(info)
        return Groups.of(find_groups(ctx.require_conn(), ctx.base, q, limit=limit))

    @strawberry.field(description="Groups with no direct members.")
    def empty_groups(self, info: Info, limit: int = 0) -> Groups:
        ctx = _ctx(info)
        return Groups.of(list_empty_groups(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Get a single group (sAMAccountName/cn).")
    def group(self, info: Info, identifier: str) -> Group | None:
        ctx = _ctx(info)
        return Group.from_entry(get_group(ctx.require_conn(), ctx.base, identifier))

    @strawberry.field(description="Members of a group (direct, or nested); as users.")
    def group_members(
        self, info: Info, identifier: str, nested: bool = False, limit: int = 0
    ) -> Users:
        ctx = _ctx(info)
        try:
            members = group_members(
                ctx.require_conn(), ctx.base, identifier, nested=nested, limit=limit
            )
        except MsadNotFoundError:
            members = []
        return Users.of(members)

    @strawberry.field(description="Is `user` a (nested) member of `group`?")
    def is_member(self, info: Info, group: str, user: str) -> bool | None:
        ctx = _ctx(info)
        try:
            return is_member(ctx.require_conn(), ctx.base, group=group, user=user)
        except MsadNotFoundError:
            return None

    @strawberry.field(
        description="Security-enabled groups, optionally restricted to one scope "
        "(global/domain_local/universal)."
    )
    def security_groups(self, info: Info, scope: str | None = None, limit: int = 0) -> Groups:
        ctx = _ctx(info)
        return Groups.of(
            find_security_groups(ctx.require_conn(), ctx.base, scope=scope, limit=limit)
        )

    @strawberry.field(description="Distribution groups (complement of security_groups).")
    def distribution_groups(self, info: Info, limit: int = 0) -> Groups:
        ctx = _ctx(info)
        return Groups.of(find_distribution_groups(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Groups with adminCount=1 (current or stale protected-group marker)."
    )
    def admin_count_groups(self, info: Info, limit: int = 0) -> Groups:
        ctx = _ctx(info)
        return Groups.of(find_admin_count_groups(ctx.require_conn(), ctx.base, limit=limit))

    # ----- computers ----------------------------------------------------
    @strawberry.field(description="Find computers by name/dns/os (* wildcards ok).")
    def computers(
        self,
        info: Info,
        name: str | None = None,
        dns: str | None = None,
        os: str | None = None,
        exclude_domain_controllers: bool = False,
        limit: int = 0,
    ) -> Computers:
        ctx = _ctx(info)
        return Computers.of(
            find_computers(
                ctx.require_conn(),
                ctx.base,
                name=name,
                dns=dns,
                os=os,
                exclude_domain_controllers=exclude_domain_controllers,
                limit=limit,
            )
        )

    @strawberry.field(description="Computers whose last logon is older than `days`.")
    def stale_computers(
        self, info: Info, days: int = 90, include_never: bool = False, limit: int = 0
    ) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            find_stale_computers(
                ctx.require_conn(), ctx.base, days=days, include_never=include_never, limit=limit
            )
        )

    @strawberry.field(description="Find computers by operatingSystem (* wildcards ok).")
    def computers_by_os(
        self, info: Info, os: str, exclude_domain_controllers: bool = False, limit: int = 0
    ) -> Computers:
        ctx = _ctx(info)
        return Computers.of(
            find_computers_by_os(
                ctx.require_conn(),
                ctx.base,
                os,
                exclude_domain_controllers=exclude_domain_controllers,
                limit=limit,
            )
        )

    @strawberry.field(description="Disabled computer accounts (ACCOUNTDISABLE UAC flag).")
    def disabled_computers(self, info: Info, limit: int = 0) -> Computers:
        ctx = _ctx(info)
        return Computers.of(find_disabled_computers(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Computers running a commonly-cited end-of-life Windows version.")
    def obsolete_os_computers(self, info: Info, limit: int = 0) -> Computers:
        ctx = _ctx(info)
        return Computers.of(find_obsolete_os_computers(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="Risk: computers with a msDS-KeyCredentialLink set (Shadow Credentials)."
    )
    def shadow_credentials_computers(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            find_shadow_credentials(
                ctx.require_conn(), ctx.base, object_class="computer", limit=limit
            )
        )

    @strawberry.field(
        description="Risk: users/computers trusted for unconstrained Kerberos delegation "
        "(domain controllers excluded unless includeDomainControllers)."
    )
    def unconstrained_delegation(
        self, info: Info, include_domain_controllers: bool = False, limit: int = 0
    ) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            find_unconstrained_delegation(
                ctx.require_conn(),
                ctx.base,
                include_domain_controllers=include_domain_controllers,
                limit=limit,
            )
        )

    @strawberry.field(description="Risk: accounts with constrained delegation.")
    def constrained_delegation(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(find_constrained_delegation(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Risk: objects with resource-based constrained delegation.")
    def rbcd(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(find_rbcd(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Risk: objects with a populated sIDHistory.")
    def sid_history(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(find_sid_history(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description='gMSA/sMSA accounts (kind: "gmsa" | "msa", both when omitted).')
    def managed_service_accounts(
        self, info: Info, kind: str | None = None, limit: int = 0
    ) -> Entries:
        ctx = _ctx(info)
        try:
            entries = find_managed_service_accounts(
                ctx.require_conn(), ctx.base, kind=kind, limit=limit
            )
        except ValueError as exc:
            raise GraphQLError(str(exc)) from exc
        return Entries.of(entries)

    @strawberry.field(description="Resolve a sAMAccountName (or DN) to its distinguished name.")
    def resolve_dn(self, info: Info, entry: str) -> str | None:
        ctx = _ctx(info)
        return get_dn(ctx.require_conn(), ctx.base, entry)

    @strawberry.field(
        description="Risk: enabled computers with no LAPS expiration time (not covered by LAPS)."
    )
    def computers_without_laps(
        self, info: Info, include_domain_controllers: bool = False, limit: int = 0
    ) -> Computers:
        ctx = _ctx(info)
        return Computers.of(
            find_computers_without_laps(
                ctx.require_conn(),
                ctx.base,
                include_domain_controllers=include_domain_controllers,
                limit=limit,
            )
        )

    @strawberry.field(description="List domain controllers (DC computer accounts).")
    def domain_controllers(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_domain_controllers(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Computer accounts grouped by operatingSystem.")
    def os_summary(self, info: Info, limit: int = 0) -> OsSummary:
        ctx = _ctx(info)
        items = summarize_computer_os(ctx.require_conn(), ctx.base, limit=limit) or []
        rows = [
            OsSummaryItem(
                operating_system=str(it.get("operatingSystem", "")),
                count=int(it.get("count", 0)),
            )
            for it in items
        ]
        return OsSummary(count=len(rows), items=rows)

    @strawberry.field(description="Get a single computer (sAMAccountName/cn/dNSHostName).")
    def computer(self, info: Info, identifier: str) -> Computer | None:
        ctx = _ctx(info)
        return Computer.from_entry(get_computer(ctx.require_conn(), ctx.base, identifier))

    # ----- contacts -------------------------------------------------------
    @strawberry.field(description="Find contacts by cn/mail/displayName (* wildcards ok).")
    def contacts(self, info: Info, q: str | None = None, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(find_contacts(ctx.require_conn(), ctx.base, q, limit=limit))

    # ----- OUs ----------------------------------------------------------
    @strawberry.field(description="Find organizational units by name (* wildcards ok).")
    def ous(self, info: Info, name: str | None = None, limit: int = 0) -> Ous:
        ctx = _ctx(info)
        return Ous.of(find_ous(ctx.require_conn(), ctx.base, name=name, limit=limit))

    @strawberry.field(description="List objects directly under an OU (by its DN).")
    def ou_contents(
        self, info: Info, ou_dn: str, object_class: str | None = None, limit: int = 0
    ) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            get_ou_contents(ctx.require_conn(), ou_dn, object_class=object_class, limit=limit)
        )

    @strawberry.field(description="Get a single OU (ou name or full DN).")
    def ou(self, info: Info, identifier: str) -> Ou | None:
        ctx = _ctx(info)
        return Ou.from_entry(get_ou(ctx.require_conn(), ctx.base, identifier))

    @strawberry.field(description="Organizational units with no nested sub-OU.")
    def empty_ous(self, info: Info, limit: int = 0) -> Ous:
        ctx = _ctx(info)
        return Ous.of(find_empty_ous(ctx.require_conn(), ctx.base, limit=limit))

    # ----- audit --------------------------------------------------------
    @strawberry.field(description="Domain object: security-relevant settings and metadata.")
    def domain_info(self, info: Info) -> Entry:
        ctx = _ctx(info)
        return Entry(entry=get_domain_info(ctx.require_conn(), ctx.base))

    @strawberry.field(description="Default domain password policy.")
    def password_policy(self, info: Info) -> Entry:
        ctx = _ctx(info)
        return Entry(entry=get_password_policy(ctx.require_conn(), ctx.base))

    @strawberry.field(description="Enabled users whose password violates the policy.")
    def password_policy_violations(
        self, info: Info, include_never_set: bool = True, limit: int = 0
    ) -> Users:
        ctx = _ctx(info)
        return Users.of(
            get_password_policy_violations(
                ctx.require_conn(), ctx.base, include_never_set=include_never_set, limit=limit
            )
        )

    @strawberry.field(description="Well-known privileged groups with member counts.")
    def privileged_groups(
        self, info: Info, with_members: bool = False, nested: bool = False
    ) -> Groups:
        ctx = _ctx(info)
        return Groups.of(
            get_privileged_groups(
                ctx.require_conn(), ctx.base, with_members=with_members, nested=nested
            )
        )

    @strawberry.field(description="Owner of each of the five FSMO roles.")
    def fsmo_roles(self, info: Info) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_fsmo_roles(ctx.require_conn(), ctx.base))

    @strawberry.field(description="AD replication topology (nTDSConnection), DCs/sites decoded.")
    def replication_connections(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_replication_connections(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Replication-conflict (CNF:) objects.")
    def replication_conflicts(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_replication_conflicts(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(
        description="One-call overview: domain, policy, FSMO, DCs, sites, trusts, replication."
    )
    def first_look(self, info: Info) -> Entry:
        ctx = _ctx(info)
        return Entry(entry=_first_look(ctx.require_conn(), ctx.base))

    @strawberry.field(
        description="rootDSE of the answering DC: naming contexts, functional levels, capabilities."
    )
    def rootdse(self, info: Info) -> Entry:
        ctx = _ctx(info)
        return Entry(entry=_get_rootdse_info(ctx.require_conn()))

    @strawberry.field(description="Domain trust relationships.")
    def trusts(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_trusts(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="AD sites from the Configuration NC.")
    def sites(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_sites(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="AD subnets (CIDR -> site) from the Configuration NC.")
    def subnets(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_subnets(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Get a single AD site by its cn (name).")
    def site(self, info: Info, identifier: str) -> Entry:
        ctx = _ctx(info)
        return Entry(entry=get_site(ctx.require_conn(), ctx.base, identifier))

    @strawberry.field(description="Get a single AD subnet by its cn (CIDR, e.g. 10.20.0.0/16).")
    def subnet(self, info: Info, identifier: str) -> Entry:
        ctx = _ctx(info)
        return Entry(entry=get_subnet(ctx.require_conn(), ctx.base, identifier))

    @strawberry.field(description="AD site links (inter-site replication topology).")
    def site_links(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_site_links(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Directory servers (DCs) from the Configuration NC.")
    def servers(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_servers(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="AD-integrated DNS zones.")
    def dns_zones(self, info: Info, zone_base: str | None = None, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            list_dns_zones(ctx.require_conn(), ctx.base, zone_base=zone_base, limit=limit)
        )

    @strawberry.field(description="DNS records of an AD-integrated zone (dnsRecord decoded).")
    def dns_records(
        self, info: Info, zone: str, zone_base: str | None = None, limit: int = 0
    ) -> Entries:
        ctx = _ctx(info)
        entries = list_dns_records(
            ctx.require_conn(), ctx.base, zone, zone_base=zone_base, limit=limit
        )
        return Entries.of(_decode_entries(entries))

    @strawberry.field(description="DHCP servers authorized in AD (authorization only).")
    def authorized_dhcp_servers(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_authorized_dhcp_servers(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Domain-based DFS namespace roots.")
    def dfs_namespaces(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_dfs_namespaces(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Group Policy Objects.")
    def gpos(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(list_gpos(ctx.require_conn(), ctx.base, limit=limit))

    @strawberry.field(description="Get a single GPO (cn GUID or displayName).")
    def gpo(self, info: Info, identifier: str) -> Entry:
        ctx = _ctx(info)
        return Entry(entry=get_gpo(ctx.require_conn(), ctx.base, identifier))

    @strawberry.field(description="Fine-grained password policies (PSOs).")
    def fine_grained_password_policies(self, info: Info, limit: int = 0) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            list_fine_grained_password_policies(ctx.require_conn(), ctx.base, limit=limit)
        )

    @strawberry.field(
        description="Objects whose whenChanged is within the last `days` days, "
        "optionally restricted to one objectClass."
    )
    def recently_modified(
        self, info: Info, days: int = 7, object_class: str | None = None, limit: int = 0
    ) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            find_recently_modified(
                ctx.require_conn(), ctx.base, days=days, object_class=object_class, limit=limit
            )
        )

    @strawberry.field(
        description="Objects whose whenCreated is within the last `days` days, "
        "optionally restricted to one objectClass."
    )
    def recently_created(
        self, info: Info, days: int = 7, object_class: str | None = None, limit: int = 0
    ) -> Entries:
        ctx = _ctx(info)
        return Entries.of(
            find_recently_created(
                ctx.require_conn(), ctx.base, days=days, object_class=object_class, limit=limit
            )
        )


schema = strawberry.Schema(query=Query)

__all__ = ["Query", "schema"]
