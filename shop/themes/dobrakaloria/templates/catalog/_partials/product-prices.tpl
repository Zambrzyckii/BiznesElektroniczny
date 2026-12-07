{extends file='parent:catalog/_partials/product-prices.tpl'}

{block name='product_price'}
  {$smarty.block.parent}
  {if $product.has_discount}
    <p class="product-lowest-price">Najniższa cena z 30 dni przed obniżką: {$product.regular_price}</p>
  {/if}
{/block}
