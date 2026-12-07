{extends file='parent:layouts/layout-both-columns.tpl'}

{block name='hook_before_body_closing_tag'}
  {include file='_partials/cookie-notice.tpl'}
  {$smarty.block.parent}
{/block}
